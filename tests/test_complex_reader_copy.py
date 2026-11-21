"""Exercise module-scoped periods and definition basis through the real R renderer."""
import copy
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from check_reader_copy import (read_copy, compare_content, validate_note, read_questionnaire_copy,
                               questionnaire_copy_errors, questionnaire_content, normalized)
from check_definition_readability import validate_questionnaire_rendering, SOURCE_RECORD_NAME


def main():
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        path = folder / '文案.md'
        text = '''# 示例
## 摘要导读
本主题定义 **1** 个变量：①“**综合结果**”。
## 定义依据
根据[方法资料](https://example.org/method)，比较两种构造。

| 方案 | 组成 |
| --- | --- |
| 甲 | 握力、视力 |
| 乙 | 握力 |

本次采用甲。
## 问卷
### 握力
#### Wave 1–2
##### 问卷设计
测量握力，记录公斤数。

| 测量 | 说明 |
| --- | ---: |
| 左手 | `A\\|B` & <tag> |

表格后的说明。
##### 测量问题
###### Q1
握力是多少公斤？
```text
准备测量
└─ 已完成 → 记录公斤数
```
### 视力
#### Wave 1
##### 问卷设计
询问视力。
##### Q3
视力怎样？
各个时期的变量名：`vision`。
适用对象：所有受访者
- 1 好 → Q4
| 项目 | 说明 |
| :--- | ---: |
| 左眼 | `A\\|B` & <script> |
| 右眼 | 普通 |
- 2 差 → Q4
跳题说明：选择差时继续。
##### Q4
第二个问题？
- 1 是
#### Wave 2
##### 问卷设计变化
改问矫正后视力。
##### Q1
矫正后视力怎样？
- 1 好
- 2 差
## Criteria
### result
#### 定义
综合结果。
#### 定义逻辑
按已定方法计算。

| 输入（单位） | 周期 | 官方原始变量 |
| --- | --- | --- |
| TG（mg/dL） | Wave 1 | `tg1` |
| TG（mg/dL） | Wave 2 | `tg2` |
| HDL-C（mg/dL） | Wave 1 | `hdl1` |
| HDL-C（mg/dL） | Wave 2 | `hdl2` |
| HDL-C（mg/dL） | Wave 3 | `hdl3` |
| 单次 | Wave 1 | - `a`<br>- `b` |
| TG（mg/dL） | Wave 3 | `tg3` |
|  | Wave 1 | `empty1` |
|  | Wave 2 | `empty2` |

| 输入 | 单位 | 官方原始变量 |
| --- | --- | --- |
| 浓度 | mg | `x` |
| 浓度 | g | `y` |
| 浓度 | g | `z` |

| 输入（单位） | 评分 |
| --- | --- |
| 相同 | 1 |
| 相同 | 2 |
#### 分类
| 类别 | 规则 |
| --- | --- |
| 数值 | 原值 |
## 小book提示
1. 第一项。说明第一项。
这是第一项的续行。
2. 第二项。说明第二项。
'''
        path.write_text(text, encoding='utf-8')
        parsed = read_copy(path)
        assert list(parsed['questionnaire']) == ['握力__Wave_1_2', '视力__Wave_1', '视力__Wave_2']
        assert parsed['questionnaire']['握力__Wave_1_2']['questions'][0]['group'] == '测量问题'
        assert 'group' not in parsed['questionnaire']['视力__Wave_1']['questions'][0]
        assert len(parsed['summary_blocks']) == 1
        design_blocks = parsed['questionnaire']['握力__Wave_1_2']['design_blocks']
        assert [b['type'] for b in design_blocks] == ['text', 'table', 'text']
        assert design_blocks[1]['rows'] == [['左手', '`A|B` & <tag>']]
        table_question = parsed['questionnaire']['视力__Wave_1']['questions'][0]
        assert table_question['text'] == '视力怎样？'
        assert table_question['notes'] == ['各个时期的变量名：`vision`。']
        assert table_question['condition'] == '所有受访者'
        assert table_question['options'] == [{'text': '1 好', 'jump': '→ Q4'}, {'text': '2 差', 'jump': '→ Q4'}]
        assert table_question['instructions'] == ['选择差时继续。']
        assert [b['type'] for b in table_question['body']] == [
            'question', 'note', 'condition', 'option', 'table', 'option', 'instruction']
        table = table_question['body'][4]
        assert table['header'] == ['项目', '说明']
        assert table['align'] == ['left', 'right']
        assert table['rows'] == [['左眼', '`A|B` & <script>'], ['右眼', '普通']]
        assert 'body' not in parsed['questionnaire']['视力__Wave_2']['questions'][0]
        bad_design = text.replace('| 左手 | `A\\|B` & <tag> |', '| 左手 | 内容 | 多余 |')
        assert bad_design != text
        malformed_path = folder / 'bad.md'
        malformed_path.write_text(bad_design, encoding='utf-8')
        try:
            read_copy(malformed_path)
        except ValueError:
            pass
        else:
            raise AssertionError('Design table with wrong column count accepted')
        malformed = text.replace('| 右眼 | 普通 |', '| 右眼 | 普通 | 多余 |')
        malformed_path = folder / 'bad.md'
        malformed_path.write_text(malformed, encoding='utf-8')
        try:
            read_copy(malformed_path)
        except ValueError:
            pass
        else:
            raise AssertionError('Questionnaire table with wrong column count accepted')
        record = {'schema_version': 6, 'questionnaire_evidence': [{
            'question_id': 'Q1', 'question_text': '握力是多少公斤？',
            'periods': ['Wave 1', 'Wave 2'], 'response_type': 'open_value', 'options': [], 'skip_logic': [],
            'rendered_in_copy': True, 'copy_locator': '问卷/握力/Q1', 'questionnaire_module': '握力'}, {
            'question_id': 'Q3', 'question_text': '视力怎样？',
            'periods': ['Wave 1'], 'response_type': 'closed_options',
            'options': [{'value': '1', 'label': '好'}, {'value': '2', 'label': '差'}],
            'skip_logic': [{'when': '1 好', 'destination': 'Q4'}, {'when': '2 差', 'destination': 'Q4'}],
            'rendered_in_copy': True, 'copy_locator': '问卷/视力/Q3', 'questionnaire_module': '视力'}]}
        assert questionnaire_copy_errors(parsed, record) == []
        ambiguous = copy.deepcopy(record)
        ambiguous['questionnaire_evidence'][0].pop('questionnaire_module')
        assert questionnaire_copy_errors(parsed, ambiguous)
        bad = copy.deepcopy(parsed)
        bad['definition_basis'] = ''
        try:
            compare_content(parsed, bad)
        except ValueError as e:
            assert 'definition_basis' in str(e)
        else:
            raise AssertionError('Dropped basis accepted')
        script = folder / 'render.R'
        script.write_text('''root <- Sys.getenv("DBCODEBOOK_DEFINITION_SKILL_ROOT")
source(file.path(root,"scripts","summary_fact_helpers.R"),encoding="UTF-8")
source(file.path(root,"scripts","render_definition_bundle.R"),encoding="UTF-8")
copy <- read_definition_copy("result")
q <- render_summary_selection_paragraph(copy$summary_selection,"#A33842")
source_content <- list(summary=render_summary_entry_paragraph(copy$summary_entry,"#A33842"),
 criteria=copy$criteria,insight=paste(copy$summary_insight_items,collapse="\\n\\n"),references="",definition_basis=copy$definition_basis,questionnaire=q)
definition_copy_check(source=source_content)
jsonlite::write_json(source_content,"source.json",auto_unbox=TRUE,pretty=TRUE)
summary <- render_summary_note_section(copy$summary_entry,copy$summary_selection,"#A33842",definition_basis=copy$definition_basis,insight_items=copy$summary_insight_items)
writeLines(c(summary,"## 定义",'<table><tr><th>Definition</th><th>Criteria</th><th>detail</th></tr>',
 paste0('<tr><td>result</td><td>',copy$criteria$result,'</td><td>分布</td></tr>'),'</table>'),"note.md",useBytes=TRUE)
definition_copy_check(note="note.md")
''', encoding='utf-8')
        env = dict(os.environ, DBCODEBOOK_DEFINITION_SKILL_ROOT=str(ROOT), DBCODEBOOK_DEFINITION_PYTHON=sys.executable)
        for key in ('LANG', 'LC_ALL', 'LC_CTYPE'):
            env.pop(key, None)
        rscript = os.environ.get('RSCRIPT', 'Rscript')
        run = subprocess.run([rscript, '--vanilla', '--encoding=UTF-8', str(script)], cwd=folder, env=env, capture_output=True, text=True, encoding='utf-8')
        assert run.returncode == 0, run.stdout + run.stderr
        note = folder / 'note.md'
        assert validate_note(path, note)['ok']
        (folder / SOURCE_RECORD_NAME).write_text(json.dumps(record,ensure_ascii=False),encoding='utf-8')
        assert validate_questionnaire_rendering(folder, folder, note.name)['rendered_question_periods'] == 3
        (folder / SOURCE_RECORD_NAME).write_text(json.dumps(ambiguous,ensure_ascii=False),encoding='utf-8')
        try:
            validate_questionnaire_rendering(folder, folder, note.name)
        except ValueError:
            pass
        else:
            raise AssertionError('Ambiguous repeated question ID accepted')
        source_content = json.loads((folder / 'source.json').read_text(encoding='utf-8'))
        assert compare_content(parsed, source_content, source=True)['ok']
        output = note.read_text(encoding='utf-8')
        criteria_html = source_content['criteria']['result']
        tables = re.findall(r'<table\b[^>]*data-criteria-table="true"[^>]*>.*?</table>', criteria_html, re.S)
        assert len(tables) == 4
        source_table, split_units, other_table, _ = tables
        assert source_table.count('rowspan="2"') == 1 and source_table.count('rowspan="3"') == 1
        assert source_table.count('TG（mg/dL）') == 2
        assert split_units.count('rowspan="2"') == 1 and split_units.count('浓度') == 2
        assert 'rowspan=' not in other_table
        assert '<code>tg1</code>' in source_table and '① <code>a</code><br>② <code>b</code>' in source_table

        def reject_criteria_change(changed):
            assert changed != criteria_html
            bad_content = copy.deepcopy(source_content)
            bad_content['criteria']['result'] = changed
            try:
                compare_content(parsed, bad_content, source=True)
            except ValueError:
                pass
            else:
                raise AssertionError('Changed Criteria table accepted')

        reject_criteria_change(criteria_html.replace('rowspan="2"', 'rowspan="3"', 1))
        reject_criteria_change(criteria_html.replace('rowspan="3"', 'rowspan="99"', 1))
        reject_criteria_change(criteria_html.replace('<code>tg2</code>', '<code>tg3</code>', 1))
        reject_criteria_change(criteria_html.replace('rowspan="2"', 'rowspan="1"', 1))
        reject_criteria_change(criteria_html.replace('>g</td>', '>mg</td>', 1))
        qhtml = source_content['questionnaire']
        assert 'rowspan=' not in qhtml
        matches = list(re.finditer(r'<table\b[^>]*data-questionnaire-table="true"[^>]*>.*?</table>', qhtml, re.S))
        assert len(matches) == 2
        design_markup, markup = [m.group() for m in matches]
        assert 'data-questionnaire-design-table="true"' in design_markup
        assert '&lt;tag&gt;' in design_markup and '<tag>' not in design_markup
        assert qhtml.index('测量握力') < qhtml.index(design_markup) < qhtml.index('表格后的说明') < qhtml.index('Q1')
        assert 'data-questionnaire-question-id="Q3"' in markup
        assert '&lt;script&gt;' in markup and '<script>' not in markup
        assert 'A|B' in markup
        before = qhtml.index('→ Q4')
        after = qhtml.index('→ Q4', before + 1)
        assert before < qhtml.index(markup) < after
        # The publication gate must associate both options and both routes with
        # the table-bearing question, including the route after the table.
        (folder / SOURCE_RECORD_NAME).write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
        assert validate_questionnaire_rendering(folder, folder, note.name)['rendered_question_periods'] == 3
        removed_route = output[:output.index('→ Q4', output.index(markup) + len(markup))] + output[output.index('→ Q4', output.index(markup) + len(markup)) + len('→ Q4'):]
        note.write_text(removed_route, encoding='utf-8')
        try:
            validate_questionnaire_rendering(folder, folder, note.name)
        except ValueError:
            pass
        else:
            raise AssertionError('Publication gate accepted missing post-table route')
        note.write_text(output, encoding='utf-8')

        def reject_questionnaire_change(changed):
            assert changed != qhtml
            changed_source = dict(source_content, questionnaire=changed)
            try:
                compare_content(parsed, changed_source, source=True)
            except ValueError:
                pass
            else:
                raise AssertionError('Changed source questionnaire accepted')
            assert qhtml in output
            note.write_text(output.replace(qhtml, changed, 1), encoding='utf-8')
            try:
                validate_note(path, note)
            except ValueError:
                pass
            else:
                raise AssertionError('Changed note questionnaire accepted')

        reject_questionnaire_change(qhtml.replace('左手', '右手', 1))
        reject_questionnaire_change(qhtml.replace(design_markup, '', 1))
        design_reordered = qhtml.replace(design_markup, '', 1)
        pos = design_reordered.index('表格后的说明') + len('表格后的说明')
        reject_questionnaire_change(design_reordered[:pos] + design_markup + design_reordered[pos:])
        moved_design = qhtml.replace(design_markup, '', 1)
        q1 = re.search(r'<[^>]*data-summary-question-id="true"[^>]*>Q1</[^>]+>', moved_design)
        assert q1
        reject_questionnaire_change(moved_design[:q1.end()] + design_markup + moved_design[q1.end():])
        reject_questionnaire_change(qhtml.replace('普通', '改变', 1))
        reject_questionnaire_change(qhtml.replace(markup, '', 1))
        reject_questionnaire_change(qhtml.replace(markup, markup + markup, 1))
        # Swap the cell values while keeping all visible characters in the same order.
        assert '左眼</td>' in markup and '>A|B' in markup
        changed_markup = markup.replace('左眼</td>', '左</td>', 1).replace('>A|B', '>眼A|B', 1)
        boundary_change = qhtml.replace(markup, changed_markup, 1)
        assert {k: normalized(v) for k, v in questionnaire_content(boundary_change).items()} == {
            k: normalized(v) for k, v in questionnaire_content(qhtml).items()}
        reject_questionnaire_change(boundary_change)
        rows = re.findall(r'<tr\b[^>]*>.*?</tr>', markup, re.S)
        assert len(rows) == 3
        swapped_rows = markup.replace(rows[1], 'ROW_SWAP_SENTINEL', 1).replace(rows[2], rows[1], 1).replace('ROW_SWAP_SENTINEL', rows[2], 1)
        reject_questionnaire_change(qhtml.replace(markup, swapped_rows, 1))
        cells = re.findall(r'<td\b[^>]*>.*?</td>', rows[1], re.S)
        assert len(cells) == 2
        swapped_cells = rows[1].replace(cells[0], 'CELL_SWAP_SENTINEL', 1).replace(cells[1], cells[0], 1).replace('CELL_SWAP_SENTINEL', cells[1], 1)
        reject_questionnaire_change(qhtml.replace(rows[1], swapped_cells, 1))
        reject_questionnaire_change(qhtml.replace('data-questionnaire-question-id="Q3"', 'data-questionnaire-question-id="Q4"', 1))
        # Place the original table under Q4, preserving the surrounding content.
        moved = qhtml.replace(markup, '', 1)
        q2 = re.search(r'<[^>]*data-summary-question-id="true"[^>]*>Q4</[^>]+>', moved)
        assert q2
        reject_questionnaire_change(moved[:q2.end()] + markup + moved[q2.end():])
        # Move it across the period boundary into Wave 2.
        wave2 = re.search(r'<[^>]*data-raw-source-period="视力__Wave_2"[^>]*>', moved)
        assert wave2
        reject_questionnaire_change(moved[:wave2.end()] + markup + moved[wave2.end():])
        # Relocate the table after the jump instruction within the same question.
        instruction = '选择差时继续。'
        assert instruction in moved
        pos = moved.index(instruction) + len(instruction)
        reject_questionnaire_change(moved[:pos] + markup + moved[pos:])
        note.write_text(output, encoding='utf-8')
        assert output.count('data-summary-insight-paragraph="true"') == 2
        assert output.count('class="summary-insight-number"') == 2
        assert '这是第一项的续行。' in output
        assert output.count('data-display="period-tabs"') == 2
        assert output.count('data-questionnaire-module-title="true"') == 2
        assert '<pre data-questionnaire-flow="true"' in output
        assert 'data-criteria-table="true"' in output
        assert '数值' in output and '原值' in output
        assert '| 甲 | 握力、视力 |' in output
        assert output.index('## 定义依据') < output.index('data-questionnaire-module=')
        note.write_text(output.replace('└─ 已完成', '  └─ 已完成'), encoding='utf-8')
        try:
            validate_note(path, note)
        except ValueError as e:
            assert '流程图' in str(e)
        else:
            raise AssertionError('Changed flowchart indentation accepted')
        note.write_text(output.replace('矫正后视力怎样？', '视力怎样？'), encoding='utf-8')
        try:
            validate_note(path, note)
        except ValueError as e:
            assert '问卷' in str(e)
        else:
            raise AssertionError('Wrong module-period text accepted')
    print('COMPLEX_READER_COPY_PASS')


if __name__ == '__main__':
    main()
