"""Narrow opt-in: preserve Anthropometrics rows; Core is same-year metadata only."""
import ast
import csv
import re
from pathlib import Path

CORE = 'MHAS_SURVEY_CORE_RESPONDENT'
PRIMARY = 'MHAS_ANCILLARY_ANTHROPOMETRICS_BIOMARKERS'
PRIMARY_FILE = 'raw_data_' + PRIMARY + '.csv'
AUXILIARY_FILE = 'raw_data_' + CORE + '.csv'
IDENTITY = ['ID', 'Wave_id', 'cunicah', 'np', 'acthog', 'ent2', 'unhhid', 'ps3']
FIXED = {
    'schema_version': 1, 'kind': 'anthropometrics_core_same_year_v1',
    'primary_file': PRIMARY_FILE, 'auxiliary_file': AUXILIARY_FILE,
    'join_keys': ['ID', 'Wave_id'], 'join_periods': ['2001', '2003', '2012'],
    'primary_periods': ['2001', '2003', '2012', '2016'],
    'join': 'left_to_primary', 'unmatched_primary': 'retain_na',
    'duplicate_auxiliary_key': 'stop', 'auxiliary_rows': 'lookup_only',
    'primary_rows': 'all_in_original_order', 'identity_policy': 'preserve_primary_unchanged',
}


def selected_pairs(record):
    pairs = {}
    aliases = set()
    for group in record.get('source_groups', []):
        ids, names = group.get('source_identities', []), group.get('raw_variables', [])
        if (not isinstance(ids,list) or not isinstance(names,list) or len(ids) != len(names)
                or any(not isinstance(x,str) or not x for x in ids+names)):
            raise ValueError('MHAS source identities and aliases differ')
        for identity, alias in zip(ids, names):
            if identity in pairs or alias in aliases:
                raise ValueError('MHAS duplicate source identity or alias')
            pairs[identity] = alias
            aliases.add(alias)
    return pairs


def validate_record(record):
    """None keeps existing behavior; a malformed declaration never enables mixing."""
    plan = (record or {}).get('mhas_primary_auxiliary')
    if plan is None:
        return None
    if (str(record.get('database', '')).upper() != 'MHAS'
            or record.get('analysis_unit', 'person_period') != 'person_period'
            or record.get('identity_keys') is not None
            or record.get('mhas_analysis_scope') is not None):
        raise ValueError('MHAS primary/auxiliary cannot use module union or another identity contract')
    if not isinstance(plan, dict) or set(plan) != set(FIXED) | {'auxiliary_bindings','primary_identity_columns'}:
        raise ValueError('Invalid MHAS primary/auxiliary declaration fields')
    if type(plan.get('schema_version')) is not int or any(plan.get(k) != value for k, value in FIXED.items()):
        raise ValueError('Only the verified Anthropometrics/Core same-year contract is supported')
    columns = plan['primary_identity_columns']
    from mhas_export_contract import SOURCE_IDENTIFIERS
    if (not isinstance(columns,list) or any(not isinstance(x,str) for x in columns)
            or not {'ID','Wave_id'} <= set(columns) or len(set(columns))!=len(columns)
            or not set(columns)<=SOURCE_IDENTIFIERS[PRIMARY]):
        raise ValueError('Primary identity columns must declare the actual original defaults')
    bindings = plan['auxiliary_bindings']
    if not isinstance(bindings, list) or not bindings:
        raise ValueError('The settled Core age/sex inputs must be explicitly bound')
    expected = {}
    reserved = set().union(*SOURCE_IDENTIFIERS.values()) | {'source_module'}
    for b in bindings:
        if not isinstance(b, dict) or set(b) != {'source_identity', 'alias', 'business_periods', 'purpose'}:
            raise ValueError('Invalid Core auxiliary binding')
        if not isinstance(b['source_identity'],str) or not isinstance(b['alias'],str):
            raise ValueError('Core auxiliary source and alias must be strings')
        m = re.fullmatch(r'([^()\s]+) \(' + CORE + r'\)', b['source_identity'])
        periods=b['business_periods']
        if (not m or not isinstance(b['purpose'],str) or b['purpose'] not in {'age','sex'}
                or not isinstance(periods,list) or not periods or any(not isinstance(p,str) for p in periods)
                or len(set(periods))!=len(periods)
                or not set(periods)<=set(FIXED['join_periods'])
                or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.]*', b['alias'])
                or b['alias'] in reserved
                or b['source_identity'] in expected):
            raise ValueError('Core auxiliary source, period, purpose or alias is not supported')
        expected[b['source_identity']] = b['alias']
    if len(set(expected.values())) != len(expected):
        raise ValueError('Core auxiliary bindings must be unique and complete')
    pairs = selected_pairs(record)
    core = {i: a for i, a in pairs.items() if i.endswith(' ('+CORE+')')}
    if core != expected or not any(i.endswith(' ('+PRIMARY+')') for i in pairs):
        raise ValueError('Core auxiliary bindings differ from selected source identities/aliases')
    if any(not (i.endswith(' ('+CORE+')') or i.endswith(' ('+PRIMARY+')')) for i in pairs):
        raise ValueError('Primary/auxiliary supports exactly two original files')
    selection = record.get('mhas_selection', {})
    if selection.get('mode') != 'raw_columns':
        raise ValueError('Primary/auxiliary requires the current raw-column selection')
    business = {}
    for item in selection.get('inputs', []):
        if item['file'] != CORE:
            continue
        for period, raw in item['period_bindings'].items():
            identity = raw+' ('+CORE+')'
            alias = item.get('period_aliases', {}).get(period, item.get('aliases', {}).get(raw))
            if identity in business and (business[identity][1]!=alias or period in business[identity][0]):
                raise ValueError('Core auxiliary business binding is duplicated or conflicts')
            business.setdefault(identity,(set(),alias))[0].add(period)
    if business != {b['source_identity']: (set(b['business_periods']), b['alias']) for b in bindings}:
        raise ValueError('Core auxiliary business periods/aliases differ from the settled selection')
    return plan


def load_lookup(directory, record):
    """Validate both native files; return indices into unmodified Core rows, or None."""
    plan = validate_record(record)
    if plan is None:
        raise ValueError('MHAS same-year auxiliary lookup requires explicit opt-in')
    directory = Path(directory)
    from mhas_export_contract import _validate_file, raw_files
    raw_files(directory,record)
    pairs = selected_pairs(record)
    with (directory/'raw_codebook.csv').open(encoding='utf-8-sig', newline='') as f:
        book = list(csv.DictReader(f))
    if {r.get('Variable'): r.get('newname') for r in book} != pairs or len(book) != len(pairs):
        raise ValueError('Primary/auxiliary dictionary differs from its bound source record')
    headers, tables = {}, {}
    for source, filename in [(PRIMARY, PRIMARY_FILE), (CORE, AUXILIARY_FILE)]:
        aliases = [a for identity, a in pairs.items() if identity.endswith(' ('+source+')')]
        _validate_file(directory/filename, source, aliases)
        with (directory/filename).open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            headers[source] = reader.fieldnames
            tables[source] = list(reader)
    from mhas_export_contract import SOURCE_IDENTIFIERS
    if [x for x in headers[PRIMARY] if x in SOURCE_IDENTIFIERS[PRIMARY]] != plan['primary_identity_columns']:
        raise ValueError('Anthropometrics must retain all actual original identity columns in order')
    for binding in plan['auxiliary_bindings']:
        if any(r[binding['alias']] != '' for r in tables[CORE] if r['Wave_id'] not in binding['business_periods']):
            raise ValueError('Core auxiliary source populated outside its verified business period')
    index = {(r['ID'], r['Wave_id']): i for i, r in enumerate(tables[CORE])}
    result = [index.get((r['ID'], r['Wave_id'])) if r['Wave_id'] in plan['join_periods'] else None
              for r in tables[PRIMARY]]
    return {'plan': plan, 'primary': tables[PRIMARY], 'auxiliary': tables[CORE],
            'primary_header': headers[PRIMARY], 'auxiliary_index': result,
            'matched_rows': sum(i is not None for i in result),
            'unmatched_rows': sum(i is None for i in result)}


def validate_analysis(directory, rows, header, record):
    lookup = load_lookup(directory, record)
    identity_columns = lookup['plan']['primary_identity_columns']
    if ('source_module' in header or not set(identity_columns) <= set(header)
            or len(header) != len(set(header))):
        raise ValueError('Auxiliary analysis must retain the main identities without a module union')
    actual = rows[1:]
    primary = lookup['primary']
    if len(actual) != len(primary):
        raise ValueError('Analysis must preserve every primary row and exclude all auxiliary-only rows')
    for values, original in zip(actual, primary):
        if len(values) != len(header):
            raise ValueError('Malformed analysis row')
        row = dict(zip(header, values))
        for name in identity_columns:
            value = row[name]
            if original[name] != '' and not isinstance(value, str):
                raise ValueError('Primary identities must remain original character cells')
            if ('' if value is None else str(value)) != original[name]:
                raise ValueError('Changed primary identity, leading zero, row order or row membership: '+name)
    return {'rows': len(primary), 'key': ['ID', 'Wave_id'],
            'primary_file': PRIMARY_FILE, 'auxiliary_file': AUXILIARY_FILE,
            'all_primary_rows_preserved_in_order': True, 'auxiliary_rows_output': 0,
            'matched_rows': lookup['matched_rows'], 'unmatched_rows': lookup['unmatched_rows']}


def parse_r_literal(text):
    """Only list/c, named literal fields and scalar literals; never evaluate R code."""
    pattern = re.compile(r'''\s*(?:("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|([A-Za-z][A-Za-z0-9_.]*)|([0-9]+L?)|([(),=]))''')
    tokens=[]; pos=0
    while pos < len(text):
        if not text[pos:].strip(): break
        m=pattern.match(text,pos)
        if not m: raise ValueError('Renderer auxiliary contract must be a literal list')
        tokens.append(m.group(0).strip());pos=m.end()
    cursor=0
    def value():
        nonlocal cursor
        if cursor>=len(tokens): raise ValueError('Incomplete renderer contract')
        token=tokens[cursor];cursor+=1
        if token.startswith(('"',"'")): return ast.literal_eval(token)
        if re.fullmatch('[0-9]+L?',token): return int(token.removesuffix('L'))
        if token not in ('list','c'): raise ValueError('Only literal list/c are allowed in renderer contract')
        if cursor>=len(tokens) or tokens[cursor]!='(': raise ValueError('Invalid R literal')
        cursor+=1; named={}; plain=[]
        while cursor<len(tokens) and tokens[cursor]!=')':
            if cursor+1<len(tokens) and tokens[cursor+1]=='=':
                key=tokens[cursor];cursor+=2
                if key in named or plain: raise ValueError('Duplicate/mixed R literal fields')
                named[key]=value()
            else:
                if named: raise ValueError('Mixed R literal fields')
                plain.append(value())
            if cursor<len(tokens) and tokens[cursor]==',': cursor+=1
            elif cursor>=len(tokens) or tokens[cursor]!=')': raise ValueError('Invalid R list separator')
        if cursor>=len(tokens): raise ValueError('Unclosed R literal')
        cursor+=1
        return named if named else plain
    result=value()
    if cursor!=len(tokens): raise ValueError('Trailing executable renderer contract text')
    return result
