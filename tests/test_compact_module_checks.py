"""Checker boundary and adversarial fixtures for modules with complete Criteria."""
from pathlib import Path
import html
import importlib.util
import json
import re
from collections import Counter
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from definition_display import resolve_display_policy
from test_definition_readability_gate import (complete_impact, load_checker as load_readability,
    initialize_fixture_audit, FIXTURE_CONTENT, render_note)


def load_output():
    spec = importlib.util.spec_from_file_location("compact_output", ROOT / "scripts/check_definition_output.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def surface(names):
    return ('<a href="#cat-defined">Defined variables</a>'
            '<summary>Defined variables</summary>'
            '<table data-defined-overview="true">' + ''.join(
                f'<tr><td><a href="#var-{html.escape(n, quote=True)}">{html.escape(n)}</a></td></tr>' for n in names)
            + '</table>' + ''.join(
                f'<span class="var-name" id="var-{html.escape(n, quote=True)}" data-defined-variable="{html.escape(n, quote=True)}">{html.escape(n)}</span>' for n in names))


def labeled_surface(names, labels):
    esc = lambda value: html.escape(value, quote=True)
    return ('<table class="heatmap-table"><tr><th>Variable</th><th>original_vars</th><th>easylabel</th></tr>'
            + ''.join(f'<tr><td><a href="#var-{esc(n)}">{esc(n)}</a></td><td>raw</td><td>{esc(labels[n])}</td></tr>' for n in names)
            + '</table>' + ''.join(f'<div><span class="var-name" id="var-{esc(n)}">{esc(n)}</span>'
                f'<div>source link</div><span class="var-summary"><b>{esc(labels[n])}</b></span></div>' for n in names))


def workbook(path, rows):
    def column(index):
        name = ""
        while index:
            index, remainder = divmod(index - 1, 26)
            name = chr(65 + remainder) + name
        return name

    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="data" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        body = ''.join(f'<row r="{i}">' + ''.join(f'<c r="{column(j)}{i}" t="inlineStr"><is><t>{html.escape(str(v))}</t></is></c>' for j, v in enumerate(row, 1)) + '</row>' for i, row in enumerate(rows, 1))
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + body + '</sheetData></worksheet>')


def assert_failure(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def main():
    c = load_output()
    from definition_order import xlsx_signature, reorder_html, reorder_r, reorder_flat_tree
    with tempfile.TemporaryDirectory() as tmp:
        from openpyxl import Workbook, load_workbook
        path=Path(tmp);book=Workbook();sheet=book.active
        sheet.append(['ID','B','A']);sheet.append(['001',3.25,None]);sheet.append(['002',0,'Never'])
        book.save(path/'before.xlsx');book.close()
        reordered=Workbook();sheet=reordered.active
        sheet.append(['ID','A','B']);sheet.append(['001',None,3.25]);sheet.append(['002','Never',0])
        reordered.save(path/'after.xlsx');reordered.close()
        assert xlsx_signature(path/'before.xlsx')==xlsx_signature(path/'after.xlsx')
        from io import BytesIO
        actual=load_workbook(BytesIO((path/'after.xlsx').read_bytes()));assert list(actual.active.values)[0]==('ID','A','B')
        actual.active['B2']=4;actual.save(path/'changed.xlsx');actual.close()
        assert xlsx_signature(path/'before.xlsx')!=xlsx_signature(path/'changed.xlsx')
        markup='<table class="heatmap-table"><tr><th>Variable</th></tr><tr><td><a href="#var-B">B</a></td></tr><tr><td><a href="#var-A">A</a></td></tr></table><div class="data-card"><span class="var-name" id="var-B">B</span><p>unchanged B</p></div><div class="data-card"><span class="var-name" id="var-A">A</span><p>unchanged A</p></div>'
        ordered=reorder_html(markup,['A','B'],{})
        assert ordered.index('#var-A')<ordered.index('#var-B') and ordered.index('id="var-A"')<ordered.index('id="var-B"')
        assert 'unchanged A' in ordered and 'unchanged B' in ordered
        source='analysis_vars <- c("B", "A")\nwrite.xlsx(db_data,"out.xlsx")\nrender_definition_bundle(summary_groups=c(B="一",A="一"))'
        ordered=reorder_r(source,['A','B'],dict(A='一',B='一'))
        assert 'analysis_vars <- c("A", "B")' in ordered and 'write.xlsx(db_data,"out.xlsx")' in ordered
        flat='```text 结果\n结果\n├─ [[result:乙]] [[meta:（0/1）]]\n└─ [[result:甲]] [[meta:（0/1）]]\n```'
        changed=reorder_flat_tree(flat,['A','B'],{'甲':'A','乙':'B'})
        assert '├─ [[result:甲]]' in changed and '└─ [[result:乙]]' in changed
        assert Counter(re.findall(r'\[\[(?:result|meta):.*?\]\]',flat))==Counter(re.findall(r'\[\[(?:result|meta):.*?\]\]',changed))
        bound=flat.replace('result:乙','result:B|乙').replace('result:甲','result:A|甲')
        assert '├─ [[result:A|甲]]' in reorder_flat_tree(bound,['A','B'],{})
        outline=bound.replace('```text','```tree').replace('├─ ','- ').replace('└─ ','- ')
        reordered_outline=reorder_flat_tree(outline,['A','B'],{})
        assert reordered_outline.index('result:A|') < reordered_outline.index('result:B|')
        assert '├' not in reordered_outline and reordered_outline.count('\n- ') == 2
        rendered='<pre data-summary-tree="true"><code>结果\n<span data-tree-role="connector">├─</span> <span data-tree-role="result" data-tree-variable="B">乙</span>\n<span data-tree-role="connector">└─</span> <span data-tree-role="result" data-tree-variable="A">甲</span></code></pre>'
        reordered=reorder_flat_tree(rendered,['A','B'],{},True)
        assert reordered.index('data-tree-variable="A"') < reordered.index('data-tree-variable="B"')
    names = [f"V.{i}" for i in range(31)]
    for kind, count, compact in (("module", 10, False), ("module", 11, False), ("module", 30, False), ("questionnaire_module", 11, False), ("standard", 11, False)):
        copy = f"---\ntopic_kind: {kind}\n---\n"
        record = dict(topic_kind="module" if kind=="questionnaire_module" else kind, approved_analysis_vars=names[:count])
        assert resolve_display_policy(copy, record=record)["compact_module"] is compact
    assert not resolve_display_policy("legacy module with 100 results", names)["compact_module"]
    assert_failure(lambda: resolve_display_policy("---\ntopic_kind: module\n---\n"))
    assert_failure(lambda: resolve_display_policy("---\ntopic_kind: module\n---\n", names, dict(topic_kind="standard")))

    with tempfile.TemporaryDirectory() as tmp:
        formal = Path(tmp)
        detail = formal / "topic_detail.html"
        good = surface(names)
        (formal / "文案.md").write_text("## 摘要导读\n检测模块。", encoding="utf-8")
        (formal / "raw_codebook.csv").write_text("newname\nraw\n", encoding="utf-8")

        def checks(note=good, detail_text=good):
            detail.write_text(detail_text, encoding="utf-8")
            results = []
            c.check_result_presentation(formal, note, names, {}, results)
            c.check_category_order(formal, note, results)
            return results

        assert all(r["ok"] for r in checks())
        # Business titles carry their role as metadata; never infer it from Chinese text.
        (formal / "文案.md").write_text("---\ntopic_kind: module\n---\n", encoding="utf-8")
        mapping = {n: "肝功能" if i < 15 else "肾功能" for i, n in enumerate(names)}
        def grouped_surface():
            overview, details = [], []
            for i, group in enumerate(dict.fromkeys(mapping.values())):
                subset = [n for n in names if mapping[n] == group]
                mark = f'data-component-group="{group}" data-variable-role="defined"'
                overview.append(f'<tr><td><a href="#cat-{i}" {mark}>{group}</a></td></tr>' + ''.join(
                    f'<tr><td><a href="#var-{n}">{n}</a></td></tr>' for n in subset))
                details.append(f'<summary {mark}>{group}</summary>' + ''.join(
                    f'<span class="var-name" id="var-{n}" data-defined-variable="{n}">{n}</span>' for n in subset))
            return '<table data-defined-overview="true">' + ''.join(overview) + '</table>' + ''.join(details)
        grouped = grouped_surface()
        planned = dict(topic_kind="module", approved_analysis_vars=names,
                       definition_plan=[dict(analysis_var=n, display_group=g) for n,g in mapping.items()])
        assert all(r["ok"] for r in checks(grouped,grouped))
        detail.write_text(grouped,encoding="utf-8")
        result=[];c.check_component_group_membership(formal,grouped,names,result,planned)
        assert result and all(r["ok"] for r in result),result
        for broken in (grouped.replace('>肝功能</summary>','>错误标题</summary>'),
                       grouped.replace('data-component-group="肝功能"','data-component-group="肾功能"',1),
                       grouped.replace('href="#var-V.0"','href="#var-V.30"')):
            result=[];c.check_component_group_membership(formal,broken,names,result,planned)
            assert any(not r['ok'] for r in result),result
        # Dots and escaped attribute values are identifiers, not CSS selectors.
        escaped = ['V.a&b', 'V."quoted"']
        parser = c.DefinedSurfaceParser()
        parser.feed(surface(escaped))
        assert parser.variables == parser.overview_variables == escaped
        for broken in (surface(names[:-1]), surface(names + [names[0]]), surface(list(reversed(names))),
                       good.replace('href="#var-V.0"', 'href="#var-Other"'),
                       good + '<span class="var-name" id="var-raw">raw</span>',
                       good.replace('id="var-V.0"', 'id="var-Other"'),
                       good + '<summary>Source variables</summary>'):
            assert any(not r["ok"] for r in checks(broken)), broken[:100]
            assert any(not r["ok"] for r in checks(detail_text=broken)), broken[:100]
        # Full mode also compares actual result order, ignoring source rows.
        result = []
        (formal / "文案.md").write_text("## 摘要导读\n无需关系树。", encoding="utf-8")
        detail.write_text(surface(list(reversed(names))), encoding="utf-8")
        c.check_result_presentation(formal, surface(names), names, {}, result)
        assert any(not r['ok'] and r['check'] == 'topic_detail.html final result order' for r in result), result

        # Final validation uses explicit variable identity, not Label equality.
        two = names[:2]
        detail.write_text(labeled_surface(two, dict.fromkeys(two, 'English label')), encoding='utf-8')
        tree = '## 摘要导读\n```text 检验\n' + '\n'.join('[[result:' + v + '|中文指标]]' for v in two) + '\n```'
        (formal / '文案.md').write_text(tree, encoding='utf-8')
        result = []
        plan = {'definition_plan': [{'analysis_var': v, 'display_name': '中文' + str(i)} for i,v in enumerate(two)]}
        c.check_result_presentation(formal, labeled_surface(two, dict.fromkeys(two, 'English label')), two, dict.fromkeys(two, 'English label'), result, plan)
        assert all(r['ok'] for r in result), result

        labels = {two[0]: '血糖（mmol/L）', two[1]: '年龄（岁）'}
        correct = labeled_surface(two, labels)
        qa = formal / 'topic_QA.txt'
        def label_checks(note=correct, detail_text=correct):
            detail.write_text(detail_text, encoding='utf-8')
            found = []
            c.check_result_presentation(formal, note, two, labels, found, plan)
            return found
        assert all(x['ok'] for x in label_checks())
        for wrong in ('Glucose', '血糖'):
            broken = correct.replace(labels[two[0]], wrong)
            assert any(not x['ok'] for x in label_checks(broken, broken))
        # Each visible surface is independently checked even if order and identity match.
        overview_bad = correct.replace('<td>血糖（mmol/L）</td>', '<td>Glucose</td>')
        detail_bad = correct.replace('<b>血糖（mmol/L）</b>', '<b>Glucose</b>')
        for broken in (overview_bad, detail_bad,
                       correct.replace('<span class="var-summary"><b>血糖（mmol/L）</b></span>', ''),
                       correct.replace('<td>血糖（mmol/L）</td>', '<td></td>')):
            assert any(not x['ok'] for x in label_checks(broken, correct))
            assert any(not x['ok'] for x in label_checks(correct, broken))
        override = {two[0]: '既定卡片标签', two[1]: '既定年龄标签'}
        overridden = labeled_surface(two, override)
        qa.write_text('- component card label overrides: '+json.dumps(override,ensure_ascii=False),encoding='utf-8')
        assert all(x['ok'] for x in label_checks(overridden, overridden))
        assert any(not x['ok'] for x in label_checks())
        for payload in ('{', 'null', '[]', '{"V.0":"部分"}',
                        json.dumps({**override, 'raw': 'source'}),
                        json.dumps({two[0]: '', two[1]: 'ok'}),
                        json.dumps({two[0]: 3, two[1]: 'ok'}),
                        '{"V.0":"a","V.0":"b","V.1":"c"}'):
            qa.write_text('- component card label overrides: '+payload,encoding='utf-8')
            assert any(not x['ok'] for x in label_checks()),payload
        qa.write_text('- component card label overrides: {}\n- component card label overrides: {}',encoding='utf-8')
        assert any(not x['ok'] for x in label_checks())
        qa.write_text('- component card label overrides: {}',encoding='utf-8')
        assert all(x['ok'] for x in label_checks())
        qa.write_text('- component card label overrides {}',encoding='utf-8')
        assert any(not x['ok'] for x in label_checks())
        qa.write_text('- component card label overrides: {}',encoding='utf-8')
        (formal/'other_QA.txt').write_text('- component card label overrides: {}',encoding='utf-8')
        ambiguous = label_checks()
        assert any(not x['ok'] and x['check']=='note visible result label expectations' for x in ambiguous)
        assert all(x['ok'] for x in ambiguous if x['check'].startswith('topic_detail.html'))
        (formal/'other_QA.txt').unlink()
        # With no override line, an existing historical QA still uses analysis labels.
        qa.write_text('existing QA without overrides',encoding='utf-8')
        assert all(x['ok'] for x in label_checks())
        qa.unlink()

        copy = "---\ntopic_kind: module\n---\n"
        (formal / "文案.md").write_text(copy, encoding="utf-8")
        record = dict(topic_kind="module", approved_analysis_vars=names)
        note = ('## 摘要导读\n' + '这是对变量模块、适用人群、调查时期和结果用途的完整说明。' * 3
                + '\n## 定义\n<table>' + ''.join(f'<tr><td class="plain-cell">{n}</td></tr>' for n in names) + '</table>\n## 定义的组分概览\n' + good)
        (formal / "note.md").write_text(note, encoding="utf-8")
        detail.write_text(good, encoding="utf-8")
        workbook(formal / "cb.xlsx", [["Variable"]] + [[n] for n in names])
        workbook(formal / "db.xlsx", [["SEQN", "YEAR"] + names])
        # Public R outline has its own tests; isolate this test to real workbook/display coverage.
        c.check_public_code_outline = lambda *args: None
        results = []
        c.check_summary_facts(formal, "db.xlsx", "cb.xlsx", results, "nhanes", record=record)
        assert all(r["ok"] for r in results), results
        assert any(r["check"] == "definition table variables and order" for r in results)
        text_results = []
        (formal / "topic_definition.html").write_text("适用人群", encoding="utf-8")
        c.check_required_user_text(formal, ["适用人群"], text_results)
        assert all(r["ok"] for r in text_results), text_results
        workbook(formal / "db.xlsx", [["SEQN", "YEAR"] + names[:-1]])
        results = []
        c.check_summary_facts(formal, "db.xlsx", "cb.xlsx", results, "nhanes", record=record)
        assert any(not r["ok"] and r["check"] == "definition variables in analysis_db" for r in results)
        (formal / "note.md").write_text("## 摘要导读\n旧模块。\n## 定义的组分概览\n" + good, encoding="utf-8")
        for kind, subset in (("module", names), ("module", names[:10]), ("questionnaire_module", names), ("standard", names)):
            (formal / "文案.md").write_text(f"---\ntopic_kind: {kind}\n---\n", encoding="utf-8")
            workbook(formal / "cb.xlsx", [["Variable"]] + [[n] for n in subset])
            results = []
            c.check_summary_facts(formal, "db.xlsx", "cb.xlsx", results, "nhanes", record=dict(topic_kind="module" if kind=="questionnaire_module" else kind, approved_analysis_vars=subset))
            assert any(not r["ok"] and r["check"] == "definition table structure" for r in results)

    r = load_readability()
    with tempfile.TemporaryDirectory() as tmp:
        formal, process = Path(tmp) / "formal", Path(tmp) / "process"
        formal.mkdir()
        complete_impact(r, formal, process)
        original = (formal / "文案.md").read_text(encoding="utf-8")
        without_criteria = original[:original.index("## Criteria")] + original[original.index("## 小book提示"):]
        for kind, count, accepted in (("module", 10, False), ("module", 11, False), ("questionnaire_module", 11, False), ("standard", 11, False)):
            (formal / "文案.md").write_text(f"---\ntopic_kind: {kind}\n---\n" + without_criteria, encoding="utf-8")
            (process / r.SOURCE_RECORD_NAME).write_text(json.dumps(dict(topic_kind="module" if kind=="questionnaire_module" else kind, approved_analysis_vars=names[:count])), encoding="utf-8")
            if accepted:
                r.validate_impact(formal, process, "025")
            else:
                try:
                    r.validate_impact(formal, process, "025")
                except ValueError:
                    pass
                else:
                    raise AssertionError("ordinary display must still require Criteria")

    # Large modules without Criteria must fail the delivery path as well.
    with tempfile.TemporaryDirectory() as tmp:
        formal, process = Path(tmp) / "formal", Path(tmp) / "process"
        formal.mkdir()
        complete_impact(r, formal, process)
        copy_path = formal / "文案.md"
        original = copy_path.read_text(encoding="utf-8")
        copy_path.write_text("---\ntopic_kind: module\n---\n" + original[:original.index("## Criteria")] + original[original.index("## 小book提示"):], encoding="utf-8")
        r.write_json(process / r.SOURCE_RECORD_NAME, dict(schema_version=1, topic_kind="module", approved_analysis_vars=names))
        assert_failure(lambda: r.validate_impact(formal, process, "025"))
    print("COMPACT_MODULE_CHECKS_PASS: all topic types require Criteria; source/order/group coverage and real workbooks")


if __name__ == "__main__":
    main()
