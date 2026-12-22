"""Validate ordinary NHANES records and explicit person-level repeated files."""
import csv
from datetime import datetime
import io
import json
import re
import zipfile
from collections import OrderedDict
from pathlib import Path

IDENTIFIERS = ('SEQN', 'YEAR')
SOURCE_TYPE = '常规(唯一SEQN)'
REPEATED_SOURCES = frozenset(('PAQIAF', 'RXQ_RX'))
FOOD_RECORD_SOURCES = frozenset(('DRXIFF', 'DR1IFF', 'DR2IFF'))
PERSON_DAILY_SOURCES = frozenset(('FPED_DR1TOT', 'FPED_DR2TOT'))
FPED_LINES = frozenset(('FPED_DR1IFF', 'FPED_DR2IFF'))
REFERENCE_RELEASES = {
    'MPED_FOOD': {'equiv9400': '1999-2000', 'equiv0102': '2001-2002', 'equiv0304': '2003-2004'},
    'CNPP_FRUIT': {'cnppmyp_v1nhanes9900_wjfrt': '1999-2000',
                   'cnppmyp_v1nhanes0102_wjfrt': '2001-2002',
                   'cnppmyp_v1nhanes0304_wjfrt': '2003-2004'},
    'CNPP_ADDENDUM': {'cnpp-mped2point0b-addendum': '2.0B'},
}
# Food composition references use their own release identities, not person-period keys.
_FNDDS_OLD = ('2001-2002', '2003-2004', '2005-2006', '2007-2008', '2009-2010', '2011-2012', '2013-2014')
_FNDDS_NEW = ('2015-2016', '2017-2018', '2019-2020', '2021-2023')


def _documents(name, versions):
    return {version: name if version in _FNDDS_OLD[:2] else name.lower() for version in versions}


# Columns appended automatically by the site. Foreign keys are not part of row identity.
RECIPE_TABLES = {
    'TSF_Rechead': (('Survey Code', 'Start Date'), (), {'1994-1998': 'Rechead'}),
    'TSF_Recing': (('Survey Code', 'Start Date', 'End Date', 'Ingredient Sequence Number'),
                   (), {'1994-1998': 'Recing'}),
    'FNDDS_MainFoodDesc': (('Food_code',), (), _documents('MainFoodDesc', _FNDDS_OLD + _FNDDS_NEW)),
    'FNDDS_SRLinks': (('Food_code', 'Seq_num'), ('Portion_code', 'SR_code', 'Retention_code'),
                      _documents('FNDDSSRLinks', _FNDDS_OLD)),
    'FNDDS_MoistNFatAdjust': (('Food_code',), (), _documents('MoistNFatAdjust', _FNDDS_OLD)),
    'FNDDS_FNDDSIngred': (('Food_code', 'Seq_num'), ('Portion_code', 'Ingredient_code', 'Retention_code'),
                          _documents('FNDDSIngred', _FNDDS_NEW)),
    'FNDDS_MoistAdjust': (('Food_code',), (), _documents('MoistAdjust', _FNDDS_NEW)),
}
REFERENCE_SOURCES = frozenset(REFERENCE_RELEASES) | frozenset(RECIPE_TABLES)
SUPPORTED_SOURCES = (FOOD_RECORD_SOURCES | REPEATED_SOURCES | PERSON_DAILY_SOURCES |
                     FPED_LINES | REFERENCE_SOURCES | {SOURCE_TYPE})
# Verified against the website companion registry; source version is not always YEAR.
FPED_RELEASES = {'FPED_DR1TOT': {'fped_dr1tot_0506': {'source_version': '2005-2006', 'year': '2005-2006'},
                 'fped_dr1tot_0708': {'source_version': '2007-2008', 'year': '2007-2008'},
                 'fped_dr1tot_0910': {'source_version': '2009-2010', 'year': '2009-2010'},
                 'fped_dr1tot_1112': {'source_version': '2011-2012', 'year': '2011-2012'},
                 'fped_dr1tot_1314': {'source_version': '2013-2014', 'year': '2013-2014'},
                 'fped_dr1tot_1516': {'source_version': '2015-2016', 'year': '2015-2016'},
                 'fped_dr1tot_1718': {'source_version': '2017-2018', 'year': '2017-2018'},
                 'fped_dr1tot_1720': {'source_version': '2017-March2020', 'year': '2017-2020'},
                 'fped_dr1tot_2123': {'source_version': '2021-2023', 'year': '2021-2023'}},
 'FPED_DR2TOT': {'fped_dr2tot_0506': {'source_version': '2005-2006', 'year': '2005-2006'},
                 'fped_dr2tot_0708': {'source_version': '2007-2008', 'year': '2007-2008'},
                 'fped_dr2tot_0910': {'source_version': '2009-2010', 'year': '2009-2010'},
                 'fped_dr2tot_1112': {'source_version': '2011-2012', 'year': '2011-2012'},
                 'fped_dr2tot_1314': {'source_version': '2013-2014', 'year': '2013-2014'},
                 'fped_dr2tot_1516': {'source_version': '2015-2016', 'year': '2015-2016'},
                 'fped_dr2tot_1718': {'source_version': '2017-2018', 'year': '2017-2018'},
                 'fped_dr2tot_1720': {'source_version': '2017-March2020', 'year': '2017-2020'},
                 'fped_dr2tot_2123': {'source_version': '2021-2023', 'year': '2021-2023'}}}
for _source_name in FPED_LINES:
    FPED_RELEASES[_source_name] = {
        name.replace('tot', 'iff'): release
        for name, release in FPED_RELEASES[_source_name.replace('IFF', 'TOT')].items()
    }
MEDICINE_LISTS = {'multum': ('inVariables', 'nVariables', 'iVariables'),
                  'icd': ('icdVariables',), 'drugnames': ('dnVariables',)}
DOCUMENT_PERIODS = {
    'PAQIAF': {'PAQIAF':'1999-2000', 'PAQIAF_B':'2001-2002', 'PAQIAF_C':'2003-2004', 'PAQIAF_D':'2005-2006'},
    'RXQ_RX': {**{('RXQ_RX' if index == 0 else 'RXQ_RX_' + chr(65 + index)):f'{1999+2*index}-{2000+2*index}' for index in range(10)}, 'P_RXQ_RX':'2017-2020'},
}
# Release identities verified from the local dictionary CDC source links.
DOCUMENT_PERIODS.update({'DRXIFF': {'DRXIFF': '1999-2000', 'DRXIFF_B': '2001-2002'},
 'DR1IFF': {'DR1IFF_C': '2003-2004',
            'DR1IFF_D': '2005-2006',
            'DR1IFF_E': '2007-2008',
            'DR1IFF_F': '2009-2010',
            'DR1IFF_G': '2011-2012',
            'DR1IFF_H': '2013-2014',
            'DR1IFF_I': '2015-2016',
            'DR1IFF_J': '2017-2018',
            'P_DR1IFF': '2017-2020',
            'DR1IFF_L': '2021-2023'},
 'DR2IFF': {'DR2IFF_C': '2003-2004',
            'DR2IFF_D': '2005-2006',
            'DR2IFF_E': '2007-2008',
            'DR2IFF_F': '2009-2010',
            'DR2IFF_G': '2011-2012',
            'DR2IFF_H': '2013-2014',
            'DR2IFF_I': '2015-2016',
            'DR2IFF_J': '2017-2018',
            'P_DR2IFF': '2017-2020',
            'DR2IFF_L': '2021-2023'}})


def document_period(source, document):
    """Use verified release filenames; never infer cycles from participant IDs."""
    stem = re.sub(r'(?i)\.xpt$', '', document.strip()).upper()
    period = DOCUMENT_PERIODS.get(source, {}).get(stem)
    if period is None:
        raise ValueError('No verified NHANES cycle mapping for ' + document)
    return period


def recipe_identity(identity):
    """Historical TSF field names contain spaces, unlike the other NHANES families."""
    return re.fullmatch(r'([^()\s]+(?: [^()\s]+)*)\s+\((TSF_Rechead|TSF_Recing)\)', identity)


def require_source_types(rows):
    for row in rows:
        match = re.fullmatch(r'([^()\s]+)\s+\((.+)\)', row['identity']) or recipe_identity(row['identity'])
        if not match or match[2] not in SUPPORTED_SOURCES:
            raise ValueError('Unsupported NHANES source: ' + row['identity'])


def _source(row):
    variable = row['Variable'].strip()
    match = re.fullmatch(r'([^()\s]+)\s+\((.+)\)', variable) or recipe_identity(variable)
    if match:
        variable, source = match.groups()
    else:
        source = SOURCE_TYPE
    if not variable or source not in SUPPORTED_SOURCES:
        raise ValueError('NHANES source identity is unsupported: ' + row['Variable'])
    expected_type = 'uniqID' if source == SOURCE_TYPE or source in PERSON_DAILY_SOURCES else 'reID'
    if source in REFERENCE_SOURCES:
        expected_type = 'noID'
    if row['File type'] != expected_type:
        raise ValueError('NHANES dictionary File type differs from its source identity')
    return source


def _identity(row, number, period=None):
    person, period = row['SEQN'], period or row['YEAR']
    if not re.fullmatch(r'[0-9]+(?:\.0+)?', person or '') or not re.fullmatch(r'[0-9]{4}-[0-9]{4}', period or ''):
        raise ValueError(f'Invalid NHANES identity at CSV row {number}')
    start, end = map(int, period.split('-'))
    if start >= end:
        raise ValueError(f'Invalid NHANES period at CSV row {number}')
    return (re.sub(r'\.0+$', '', person).lstrip('0') or '0', period)


def _food_key(value, field, number):
    if not re.fullmatch(r'[0-9]+(?:\.0+)?', value or ''):
        raise ValueError(f'Invalid {field} at CSV row {number}')
    return int(value.partition('.')[0])


def _validate_companion(path, source, selected, names):
    recipe = RECIPE_TABLES.get(source)
    lookup = source in REFERENCE_SOURCES
    prefix = ['RowIndex', 'DOC_FILE', 'SOURCE_VERSION']
    if recipe:
        primary, foreign, documents_by_version = recipe
        fields = primary + foreign
    elif lookup:
        fields = ['FOODCODE', 'MODCODE']
    else:
        day = source[-4]
        prefix += ['YEAR', 'SEQN']
        fields = [f'DR{day}ILINE', f'DR{day}IFDCD', f'DR{day}MC']
    aliases = [names.get(k, k) for k in fields]
    header = prefix + aliases + [k for k in selected if k not in aliases]
    if len(header) != len(set(header)) or any(names.get(k, k) in selected and k not in names for k in fields):
        raise ValueError('Aliased NHANES companion key collision')
    seen, documents, periods, persons = set(), set(), set(), set()
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != header:
            raise ValueError('Unexpected NHANES companion columns: ' + path.name)
        for n, row in enumerate(reader, 2):
            if row['RowIndex'] != str(n - 1) or None in row or row[header[-1]] is None:
                raise ValueError(f'Invalid companion row at {path.name}:{n}')
            doc, version = row['DOC_FILE'], row['SOURCE_VERSION']
            documents.add(doc)
            if recipe:
                if documents_by_version.get(version) != doc:
                    raise ValueError(f'Invalid {source} document or version at row {n}')
                parts = []
                for field, alias in zip(primary, aliases):
                    value = row[alias]
                    if field in ('Start Date', 'End Date'):
                        stamp = datetime.strptime(value, '%m/%d/%Y').date()
                        if field == 'End Date' and stamp < parts[1]:
                            raise ValueError(f'Reversed TSF date range at row {n}')
                        parts.append(stamp)
                    else:
                        parts.append(_food_key(value, field, n))
                key = (version, *parts)
                periods.add(version)
            elif lookup:
                if REFERENCE_RELEASES[source].get(doc) != version:
                    raise ValueError('Food reference document/version mismatch')
                code, mod = (row[k] for k in aliases)
                single = source == 'CNPP_FRUIT' and version != '2003-2004'
                if single and mod:
                    raise ValueError('Unexpected modification code in single-key CNPP reference')
                key = (version, _food_key(code, 'FOODCODE', n),
                       None if single else _food_key(mod, 'MODCODE', n))
                periods.add(version)
            else:
                if FPED_RELEASES[source].get(doc) != dict(source_version=version, year=row['YEAR']):
                    raise ValueError('FPED line document/version/period mismatch')
                person = _identity(row, n)
                persons.add(person)
                periods.add(row['YEAR'])
                line, code, mod = (row[k] for k in aliases)
                _food_key(code, 'food code', n)
                if mod:
                    _food_key(mod, 'modification code', n)
                key = (*person, _food_key(line, 'food line', n))
            if key in seen:
                raise ValueError(f'Duplicate {source} key at row {n}')
            seen.add(key)
    if not seen:
        raise ValueError('Empty companion export: ' + path.name)
    facts = dict(rows=len(seen), header=header, source_type=source, source_documents=sorted(documents),
                 provenance_columns=prefix[:3], periods=sorted(periods))
    if recipe:
        key_aliases = aliases[:len(primary)]
        facts.update(record_unit='food_reference', keys=['SOURCE_VERSION', *key_aliases],
                     keys_by_version={v: key_aliases for v in sorted(periods)})
    elif lookup:
        facts.update(record_unit='food_reference', keys=['SOURCE_VERSION', *aliases],
                     keys_by_version={v: aliases[:1] if source == 'CNPP_FRUIT' and v != '2003-2004'
                                      else aliases for v in sorted(periods)})
    else:
        facts.update(record_unit='person_food_records', keys=[*IDENTIFIERS, aliases[0]],
                     aggregation_keys=list(IDENTIFIERS), person_periods=len(persons),
                     repeated_rows=len(seen) - len(persons))
    return facts


def validate_package(root, members, aliases):
    root = Path(root)
    defaults = {'SEQN', 'YEAR', 'DOC_FILE', 'RowIndex', 'SOURCE_VERSION'}
    if len(set(aliases)) != len(aliases) or set(aliases) & defaults:
        raise ValueError('NHANES aliases must be unique and exclude default identities')
    with (root / 'raw_codebook.csv').open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        if not {'Variable', 'File type', 'newname'}.issubset(reader.fieldnames or []):
            raise ValueError('NHANES dictionary fields missing')
        rows = list(reader)
    if len(rows) != len(aliases) or {r['newname'] for r in rows} != set(aliases):
        raise ValueError('NHANES dictionary aliases differ from selected sources')
    groups, renames = OrderedDict(), {}
    for row in rows:
        source = _source(row)
        original = row['Variable'].split(' (', 1)[0]
        if source in FOOD_RECORD_SOURCES | FPED_LINES | REFERENCE_SOURCES and original in renames.setdefault(source, {}):
            raise ValueError('Duplicate NHANES dictionary source identity')
        renames.setdefault(source, {})[original] = row['newname']
        groups.setdefault(source, []).append(row['newname'])
    expected = {('raw_data.csv' if source == SOURCE_TYPE else f'raw_data_{source}.csv'):source for source in groups}
    if len(members) != len(expected) or set(members) != set(expected):
        raise ValueError('NHANES data files differ from selected source types')
    facts = {}
    for filename, source in expected.items():
        if source in REFERENCE_SOURCES or source in FPED_LINES:
            facts[filename] = _validate_companion(root / filename, source, groups[source], renames[source])
            continue
        daily = source in PERSON_DAILY_SOURCES
        food = source in FOOD_RECORD_SOURCES
        repeated = source in REPEATED_SOURCES or food
        prefix = ['RowIndex', 'DOC_FILE', 'SEQN'] if repeated else list(IDENTIFIERS)
        if daily:
            prefix = ['RowIndex', 'DOC_FILE', 'SOURCE_VERSION', 'YEAR', 'SEQN']
        keys, periods, documents, total = set(), set(), set(), 0
        with (root / filename).open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            header = reader.fieldnames or []
            has_year = 'YEAR' in header
            if repeated and has_year:
                prefix.append('YEAR')
            if source in ('DR1IFF', 'DR2IFF'):
                # Website defaults precede selected fields, even when selected and renamed.
                day = source[2]
                prefix += [f'DR{day}ILINE', f'DR{day}IFDCD']
            if food:
                prefix = [renames[source].get(name, name) for name in prefix]
                expected_header = prefix + [name for name in groups[source] if name not in prefix]
            else:
                expected_header = prefix + groups[source]
            if len(set(expected_header)) != len(expected_header) or header != expected_header:
                raise ValueError('NHANES identity or selected columns differ in ' + filename)
            for number, row in enumerate(reader, 2):
                if daily:
                    if row['RowIndex'] != str(number-1):
                        raise ValueError('Invalid FPED export row index')
                    mapped = FPED_RELEASES[source].get(row['DOC_FILE'])
                    if mapped is None or row['SOURCE_VERSION'] != mapped['source_version'] or row['YEAR'] != mapped['year']:
                        raise ValueError('FPED source document/version/period mismatch')
                    documents.add(row['DOC_FILE'])
                    period = mapped['year']
                elif repeated:
                    if row['RowIndex'] != str(number-1) or not row['DOC_FILE'].strip():
                        raise ValueError(f'Invalid repeated-file provenance at {filename}:{number}')
                    documents.add(row['DOC_FILE'])
                    mapped = document_period(source, row['DOC_FILE'])
                    if has_year and row['YEAR'] != mapped:
                        raise ValueError(f'Conflicting YEAR and DOC_FILE at {filename}:{number}')
                    period = row['YEAR'] if has_year else mapped
                else:
                    period = row['YEAR']
                key = _identity(row, number, period)
                if not repeated and key in keys:
                    raise ValueError(f'Duplicate NHANES person-period at CSV row {number}')
                keys.add(key)
                periods.add(period)
                total += 1
        if not total:
            raise ValueError('NHANES export contains no rows in ' + filename)
        facts[filename] = {'rows':total, 'keys':list(IDENTIFIERS) if has_year else ['SEQN','DOC_FILE'], 'periods':sorted(periods), 'header':header}
        if daily:
            facts[filename].update(source_type=source, record_unit='person_daily_total',
                join_keys=list(IDENTIFIERS), source_documents=sorted(documents),
                provenance_columns=['RowIndex', 'DOC_FILE', 'SOURCE_VERSION'])
        if food:
            facts[filename].update(aggregation_keys=list(IDENTIFIERS))
        if repeated:
            facts[filename].update(source_type=source, record_unit='person_food_records' if food else 'repeated_person_records',
                person_periods=len(keys), repeated_rows=total-len(keys), provenance_columns=['RowIndex','DOC_FILE'],
                source_documents=sorted(documents))
            if not has_year:
                facts[filename].update(aggregation_keys=list(IDENTIFIERS),
                    period_derivation='DOC_FILE verified release mapping; raw CSV unchanged',
                    document_periods={d:document_period(source,d) for d in sorted(documents)})
    if list(facts) == ['raw_data.csv']:
        return facts['raw_data.csv']
    return {'files':facts}


def build_medicine_download_action(base_url, attempt_id, attempt_file, variables):
    """Use the existing bound-tab download receiver for the separate medicine UI."""
    from urllib.parse import urlsplit
    origin = base_url.rstrip('/')
    if urlsplit(origin).scheme not in {'http', 'https'} or not urlsplit(origin).netloc:
        raise ValueError('Medicine export requires an absolute website URL')
    if not variables or len({v['variable'] for v in variables}) != len(variables):
        raise ValueError('Medicine variables must be nonempty and unique')
    for item in variables:
        if item.get('list_id') not in sum(MEDICINE_LISTS.values(), ()) or not item.get('selected_values'):
            raise ValueError('Medicine source needs its observed list and selected values')
    url = origin + '/home/medicine/'
    script = '''
if (page.url().split('?')[0] !== EXPECTED_URL) throw new Error('Not the medicine export page');
const specs = EXPECTED_SPECS;
const actual = await page.locator('.stored-variable-item').evaluateAll(es => es.map(e => ({
  variable:e.getAttribute('data-variable-name'), list_id:e.parentElement.id,
  selected_values:JSON.parse(e.getAttribute('data-match-values'))
})));
const normalize = rows => JSON.stringify(rows.map(r=>({...r,selected_values:[...r.selected_values].sort()})).sort((a,b)=>a.variable.localeCompare(b.variable)));
if (normalize(actual) !== normalize(specs)) throw new Error('Medicine selection differs from confirmed specification');
const receiver = downloadCapture(page, downloadAttemptId, downloadTarget);
const responsePromise = page.waitForResponse(r => r.url().split('?')[0] === EXPECTED_URL + 'download_all/' && r.request().method() === 'POST', {timeout:20000});
dbCodeBookMarkDownloadClickRequested();
await page.getByRole('button', {name:'下载变量',exact:true}).click();
try {
  const response = await responsePromise;
  if (!response.ok() || (response.headers()['content-type'] || '').includes('application/json')) {
    receiver.reject(await response.text());
  }
} catch (error) { /* Unknown response: observe the same download, never reclick. */ }
actionResult = await observeDownload(page, downloadAttemptId);
'''.replace('EXPECTED_URL', json.dumps(url)).replace('EXPECTED_SPECS', json.dumps(variables, ensure_ascii=False))
    return {'database':'nhanes', 'source_kind':'medicine', 'url':url,
            'attempt_id':attempt_id, 'attempt_file':str(Path(attempt_file).resolve()),
            'variables':variables, 'run_script':script, 'timeout_ms':45000}


def validate_medicine_package(archive, variables):
    """Check the original special export, including its SEQN-only join contract."""
    names = [v['variable'] for v in variables]
    if not names or len(set(names)) != len(names):
        raise ValueError('Medicine specification must contain unique variables')
    with zipfile.ZipFile(archive) as package:
        if set(package.namelist()) != {'raw_drug.csv','raw_drug_detail.txt'}:
            raise ValueError('Unexpected medicine export members')
        detail = package.read('raw_drug_detail.txt').decode('utf-8-sig')
        reader = csv.DictReader(io.StringIO(package.read('raw_drug.csv').decode('utf-8-sig')))
        if reader.fieldnames != ['SEQN', *names]:
            raise ValueError('Medicine export columns differ from selected variables')
        persons, total = set(), 0
        for number, row in enumerate(reader, 2):
            person = row['SEQN']
            if not re.fullmatch(r'[0-9]+(?:\.0+)?', person or ''):
                raise ValueError(f'Invalid medicine SEQN at row {number}')
            key = re.sub(r'\.0+$', '', person).lstrip('0') or '0'
            if key in persons:
                raise ValueError(f'Duplicate medicine SEQN at row {number}')
            if any(row[name] not in {'0','1','0.0','1.0'} for name in names):
                raise ValueError(f'Nonbinary medicine flag at row {number}')
            persons.add(key)
            total += 1
    if not total:
        raise ValueError('Medicine export is empty')
    blocks = re.split(r'(?m)^变量名[:：]\s*', detail)[1:]
    records = {block.splitlines()[0].strip():block for block in blocks}
    if set(records) != set(names):
        raise ValueError('Medicine detail names differ from CSV')
    for item in variables:
        block = records[item['variable']]
        if any(value not in block for value in item['selected_values']):
            raise ValueError('Medicine detail omits the selected source category')
    return {'rows':total, 'keys':['SEQN'], 'header':['SEQN',*names],
            'source_kind':'medicine', 'detail_file':'raw_drug_detail.txt'}


def medicine_source_columns(formal, record):
    """Verify the separate original package before admitting its used output columns."""
    export = record.get('medicine_export')
    if not export:
        return []
    formal = Path(formal)
    archive = formal / 'bookapp_medicine_download.zip'
    facts = validate_medicine_package(archive, export['variables'])
    with zipfile.ZipFile(archive) as package:
        for filename in ('raw_drug.csv','raw_drug_detail.txt'):
            if (formal / filename).read_bytes() != package.read(filename):
                raise ValueError('Medicine file differs from original archive: ' + filename)
    used = export.get('used_fields', [])
    if (not used or len(set(used)) != len(used) or
            not set(used) <= set(facts['header']) - {'SEQN'}):
        raise ValueError('Invalid medicine used_fields')
    return used
