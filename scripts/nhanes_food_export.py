"""Native food-selection export: expressions, food lineage and person-day outputs."""
import csv
import io
import json
import math
import re
import zipfile
from pathlib import Path
from nhanes_food_text import parse_food_text

MEMBERS = {'raw_food.csv', 'food_definitions.txt'}
JSON_MEMBERS = {'raw_food.csv', 'food_definitions.json'}
LEGACY_MEMBERS = JSON_MEMBERS | {'raw_food_codebook.csv', 'food_classes.csv'}
PERIODS = ['1999-2000', '2001-2002', '2003-2004', '2005-2006', '2007-2008',
           '2009-2010', '2011-2012', '2013-2014', '2015-2016', '2017-2018',
           '2017-2020', '2021-2023']
VERSIONS = set(PERIODS) - {'2017-2020'} | {'2019-2020'}


def food_contract(record):
    export = (record or {}).get('food_export')
    if export is None:
        return None
    if str(record.get('database', '')).upper() != 'NHANES' or export.get('schema_version') != 1:
        raise ValueError('Food export requires NHANES and schema_version 1')
    if export.get('archive') != 'bookapp_food_download.zip':
        raise ValueError('Food archive must be bookapp_food_download.zip')
    used = export.get('used_fields')
    if not isinstance(used, list) or not used or len(set(used)) != len(used):
        raise ValueError('Food used_fields must be a nonempty unique list')
    return export


def expression_sources(document):
    """Accept the page's compact expression and versioned envelope, without site imports."""
    if not isinstance(document, dict):
        raise ValueError('Food expressions must be an object')
    if 'format' in document:
        if (document['format'] != 'dbcodebook.nhanes.food-definitions' or
                document.get('schema_version') != 1 or document.get('calculation_rule') != 'food-code-union-v1'):
            raise ValueError('Unsupported food expression format or calculation rule')
    specs = document.get('definitions', [document])
    if not isinstance(specs, list) or not specs:
        raise ValueError('Empty food definitions')
    names, columns, foods, periods = set(), {}, {}, {}
    for spec in specs:
        name = spec.get('name', '')
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', name) or name in names:
            raise ValueError('Invalid or duplicate food definition name')
        names.add(name)
        days, outputs = spec.get('days', [1, 2]), spec.get('outputs', ['flag', 'grams'])
        if (not days or any(type(d) is not int or d not in (1, 2) for d in days) or
                len(set(days)) != len(days) or not outputs or
                not set(outputs) <= {'flag', 'grams'} or len(set(outputs)) != len(outputs)):
            raise ValueError('Invalid food days or outputs')
        selections = spec.get('selections')
        if selections is None:
            compact = spec.get('foods')
            if not isinstance(compact, dict) or not compact:
                raise ValueError('Missing versioned foods')
            selections = []
            for version, values in compact.items():
                if isinstance(values, dict):
                    if any(not isinstance(v, str) or not v.strip() for v in values.values()):
                        raise ValueError('Invalid food description')
                    codes = list(values)
                else:
                    codes = values
                if not isinstance(codes, list) or not codes or len(set(map(str, codes))) != len(codes):
                    raise ValueError('Empty or duplicate food codes')
                overrides = spec.get('overrides', [])
                if not isinstance(overrides, list):
                    raise ValueError('Invalid food overrides')
                for override in overrides:
                    if (not isinstance(override, dict) or override.get('version') not in compact or
                            set(override) - {'version', 'codes', 'cycles', 'combined_period_confirmed'}):
                        raise ValueError('Invalid food override')
                    if 'codes' in override and (not isinstance(override['codes'], list) or not override['codes'] or
                            not set(override['codes']) <= set(compact[override['version']])):
                        raise ValueError('Food override contains unselected codes')
                for code in codes:
                    matches = [o for o in overrides if o['version'] == version and
                               ('codes' not in o or code in o['codes'])]
                    if len(matches) > 1:
                        raise ValueError('Overlapping food overrides')
                    override = matches[0] if matches else {}
                    selections.append({'dataset': 'NHANES' if version == '1999-2000' else 'FNDDS',
                        'version': version, 'cycles': override.get('cycles', ['2017-2020' if version == '2019-2020' else version]),
                        'food_codes': [code]})
        if not isinstance(selections, list) or not selections:
            raise ValueError('Empty food selections')
        periods[name] = set()
        for group in selections:
            version, cycles, codes = group.get('version'), group.get('cycles'), group.get('food_codes')
            dataset = group.get('dataset')
            if version not in VERSIONS or dataset != ('NHANES' if version == '1999-2000' else 'FNDDS'):
                raise ValueError('Unknown food dataset/version')
            if not isinstance(cycles, list) or not cycles or len(set(cycles)) != len(cycles):
                raise ValueError('Invalid food cycles')
            allowed = {version} if version != '2019-2020' else {'2017-2020'}
            if version == '2017-2018':
                allowed.add('2017-2020')
            if not set(cycles) <= allowed:
                raise ValueError('Food version/period mismatch')
            if not isinstance(codes, list) or not codes or len(set(map(str, codes))) != len(codes):
                raise ValueError('Empty or duplicate food codes')
            for code in codes:
                if not re.fullmatch(r'\d{8}', str(code)):
                    raise ValueError('Invalid food code')
                for cycle in cycles:
                    key = (name, version, cycle, str(code))
                    if key in foods:
                        raise ValueError('Repeated food-period selection')
                    foods[key] = dataset
            periods[name].update(cycles)
        for day in days:
            for output in outputs:
                column = name + ('_g' if output == 'grams' else '') + f'_d{day}'
                if column in columns:
                    raise ValueError('Colliding food output names')
                description = '是否摄入' if output == 'flag' else '摄入克数'
                columns[column] = {'definition': name, 'day': day, 'output': output,
                    'label': f"{spec.get('label', name)}（第{day}天，{description}）"}
    return columns, foods, periods


def validate_food_package(root, record):
    root = Path(root)
    export = food_contract(record)
    if export is None:
        raise ValueError('Missing explicit food_export contract')
    archive = root / export['archive']
    with zipfile.ZipFile(archive) as package:
        members = set(package.namelist())
        if len(package.namelist()) != len(members) or members not in (MEMBERS, JSON_MEMBERS, LEGACY_MEMBERS):
            raise ValueError('Unexpected food export members')
        for name in members:
            if (root / name).read_bytes() != package.read(name):
                raise ValueError('Food file changed after download: ' + name)
        expression_file = 'food_definitions.txt' if 'food_definitions.txt' in members else 'food_definitions.json'
        expression = package.read(expression_file).decode('utf-8-sig')
        document = parse_food_text(expression) if expression_file.endswith('.txt') else json.loads(expression)
        columns, expected, periods = expression_sources(document)
        def rows(name):
            return csv.DictReader(io.StringIO(package.read(name).decode('utf-8-sig')))
        book_rows = [{'Variable': name, 'newname': name, 'Label': value['label'],
                      'Cycles': ', '.join(sorted(periods[value['definition']])), 'Notes': ''}
                     for name, value in columns.items()]
        if 'raw_food_codebook.csv' in members:
            book = rows('raw_food_codebook.csv')
            if not {'Variable', 'Label', 'Cycles', 'Notes'} <= set(book.fieldnames or []):
                raise ValueError('Food codebook missing columns')
            if [r['Variable'] for r in book] != list(columns):
                raise ValueError('Food dictionary/expressions differ')
        used = export['used_fields']
        if not set(used) <= columns.keys():
            raise ValueError('Food used_fields absent from export')
        if 'food_classes.csv' in members:
            classes, actual = rows('food_classes.csv'), {}
            for row in classes:
                key = (row['definition'], row['SOURCE_VERSION'], row['YEAR'], row['food_code'])
                if key in actual:
                    raise ValueError('Duplicate food lineage')
                actual[key] = row.get('dataset', 'NHANES' if row['SOURCE_VERSION'] == '1999-2000' else 'FNDDS')
            if actual != expected:
                raise ValueError('Food classes differ from expressions')
        data, keys, count = rows('raw_food.csv'), set(), 0
        if data.fieldnames != ['SEQN', 'YEAR', *columns]:
            raise ValueError('Food data columns differ from expressions')
        for row in data:
            person, cycle = row['SEQN'], row['YEAR']
            if not re.fullmatch(r'[0-9]+(?:\.0+)?', person or '') or cycle not in PERIODS:
                raise ValueError('Invalid food person-period key')
            key = (re.sub(r'\.0+$', '', person).lstrip('0') or '0', cycle)
            if key in keys:
                raise ValueError('Duplicate food person-period key')
            keys.add(key)
            count += 1
            for column, spec in columns.items():
                value = row[column]
                if value in {'', 'NA'}:
                    continue
                number = float(value)
                if not math.isfinite(number) or number < 0 or (spec['output'] == 'flag' and number not in (0, 1)):
                    raise ValueError('Invalid food output: ' + column)
                if cycle not in periods[spec['definition']] or (spec['day'] == 2 and cycle in PERIODS[:2]):
                    raise ValueError('Food output outside selected period/day')
        if not count:
            raise ValueError('Empty food export')
    return {'archive': str(archive), 'files': sorted(members), 'rows': count, 'codebook': book_rows,
            'dictionary_file': 'raw_food_codebook.csv' if 'raw_food_codebook.csv' in members else expression_file,
            'header': ['SEQN', 'YEAR', *columns], 'used_fields': used,
            'source_kind': 'food_selection', 'food_period_rows': len(expected),
            'field_periods': {c: sorted(periods[columns[c]['definition']]) for c in used}}
