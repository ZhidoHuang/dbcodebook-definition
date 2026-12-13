"""Readable food selections. No website dependencies; mirrored by the definition Skill."""
import re

PERIOD = r'\d{4}[-–]\d{4}'
HEADING = re.compile(rf'^({PERIOD}(?:、{PERIOD})*)(?:（来源版本：({PERIOD})）)?$')
FOOD = re.compile(r'^(\d{8})\s+(.+)$')


def parse_food_text(text):
    definitions, current, group = [], None, None
    metadata = set()
    for number, raw in enumerate(text.lstrip('\ufeff').splitlines(), 1):
        line = raw.strip()
        if not line or line == '---':
            continue
        if line.startswith('定义名称：'):
            current = {'label': line[len('定义名称：'):], 'days': [1, 2],
                       'outputs': ['flag', 'grams'], 'selections': []}
            definitions.append(current)
            group, metadata = None, set()
            continue
        if current is None:
            raise ValueError(f'第{number}行：请先填写“定义名称：”。')
        if raw.startswith('  ') and 'name' not in current:
            current['label'] += '\n' + raw[2:]
            continue
        fields = {'变量名：': 'name', '回顾日：': 'days', '输出指标：': 'outputs'}
        field = next((prefix for prefix in fields if line.startswith(prefix)), None)
        if field:
            key, value = fields[field], line[len(field):]
            if key in metadata or group is not None:
                raise ValueError(f'第{number}行：定义设置重复或位置不正确。')
            metadata.add(key)
            if key == 'days':
                labels = value.split('、')
                if any(x not in ('第1天', '第2天') for x in labels):
                    raise ValueError(f'第{number}行：回顾日应为第1天或第2天。')
                value = [int(x[1]) for x in labels]
            elif key == 'outputs':
                labels = value.split('、')
                if any(x not in ('是否摄入', '摄入克数') for x in labels):
                    raise ValueError(f'第{number}行：输出指标无法识别。')
                value = ['flag' if x == '是否摄入' else 'grams' for x in labels]
            current[key] = value
            continue
        heading = HEADING.fullmatch(line)
        if heading:
            cycles = heading[1].replace('–', '-').split('、')
            version = (heading[2] or cycles[0]).replace('–', '-')
            group = {'dataset': 'NHANES' if version == '1999-2000' else 'FNDDS',
                     'version': version, 'cycles': cycles, 'combined_period_confirmed': False,
                     'food_codes': []}
            current['selections'].append(group)
            continue
        if line == '合并期使用已确认：是' and group is not None and not group['food_codes']:
            group['combined_period_confirmed'] = True
            continue
        food = FOOD.fullmatch(line)
        if food and group is not None:
            if food[1] in group['food_codes']:
                raise ValueError(f'第{number}行：食品编码重复。')
            group['food_codes'].append(food[1])
            continue
        raise ValueError(f'第{number}行无法识别：{line[:80]}')
    if not definitions or len(definitions) > 100:
        raise ValueError('食品清单须包含1至100个定义。')
    for definition in definitions:
        if not definition.get('name') or not definition['label'].strip() or not definition['selections']:
            raise ValueError('每个定义须有名称、变量名及食品选择。')
        if any(not g['food_codes'] for g in definition['selections']):
            raise ValueError('年份下未填写食品编码和名称。')
    return {'format': 'dbcodebook.nhanes.food-definitions', 'schema_version': 1,
            'calculation_rule': 'food-code-union-v1', 'definitions': definitions}


def dumps_food_text(specs):
    blocks = []
    for spec in specs:
        # Indented continuation lines preserve multiline definition labels.
        lines = ['定义名称：' + spec['label'].replace('\n', '\n  '), '变量名：' + spec['name']]
        if spec['days'] != [1, 2]:
            lines.append('回顾日：' + '、'.join(f'第{day}天' for day in spec['days']))
        if spec['outputs'] != ['flag', 'grams']:
            lines.append('输出指标：' + '、'.join('是否摄入' if x == 'flag' else '摄入克数' for x in spec['outputs']))
        previous = None
        for item in spec['items']:
            identity = (item['version'], tuple(item['cycles']), item.get('combined_period_confirmed', False))
            if identity != previous:
                heading = '、'.join(item['cycles'])
                if item['cycles'] != [item['version']]:
                    heading += '（来源版本：' + item['version'] + '）'
                lines.extend(['', heading])
                if item.get('combined_period_confirmed', False):
                    lines.append('合并期使用已确认：是')
                previous = identity
            lines.append(item['code'] + '  ' + ' '.join(item['name'].split()))
        blocks.append('\n'.join(lines))
    return '\n\n---\n\n'.join(blocks) + '\n'
