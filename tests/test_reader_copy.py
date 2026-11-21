from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_reader_copy import compare_content, read_copy, validate_note, require_equal, criteria_fields, read_questionnaire_copy, sections, validate_summary_numbers, format_copy_abbreviations


def rejects(action, reason):
    try:
        action()
    except ValueError as error:
        assert reason in str(error), str(error)
    else:
        raise AssertionError(f"Expected rejection: {reason}")


def render_note(content):
    rows = []
    for variable, fields in content["criteria"].items():
        body = "".join(
            f'<div data-criteria-heading="true">{name}</div>'
            + "".join(f'<div data-criteria-item="true">{line}</div>' for line in text.splitlines())
            for name, text in fields.items()
        )
        rows.append(f'<tr><td class="plain-cell">{variable}</td><td>{body}</td><td>distribution</td></tr>')
    insight = (f'<div data-summary-insight-body="true">{content["insight"]}</div>' if content["insight"] else "")
    summary = re.sub(r'\*\*(.*?)\*\*', r'<span data-summary-concept="true">\1</span>', content["summary"])
    return (f'## 摘要导读\n{summary}\n<div class="raw-source-structure">questionnaire</div>\n'
            f'{insight}\n## 定义\n<table><tr><th>Definition</th><th>Criteria</th><th>detail</th></tr>'
            + "".join(rows) + f'</table>\n## 参考资料说明\n{content["references"]}\n## 材料\n')


def test_abbreviation_order(folder):
    path = folder / "abbreviations.md"
    path.write_text("""## 摘要导读
定义①“**SBP**”。

```tree
血压
- [[result:SBP|收缩压（SBP）]] [[meta:mmHg]]
```

## Criteria
### SBP
#### 定义
收缩压（SBP）与 MAP。保留字段 `SBP` 和 SBP_source。
#### 定义逻辑
取有效读数。
#### 分类
- [SBP] 原值。

## 小book提示
MAP 由设备记录。

## 术语
- 收缩压（SBP）
- 平均动脉压（MAP）
""".replace("`", chr(96)), encoding="utf-8")
    record = {"definition_plan": [{"analysis_var": "SBP", "display_name": "收缩压（SBP）", "unit": "mmHg"}]}
    content = read_copy(path, ["SBP"], record, require_result_identity=True)
    assert content["summary"].count("收缩压（SBP）") == 1
    assert 'data-tree-variable="SBP">SBP<' in content["summary_blocks"][1]["role_html"]
    assert content["insight"] == "平均动脉压（MAP） 由设备记录。"
    assert content["criteria"]["SBP"]["定义"] == "SBP与 MAP。保留字段 `SBP` 和 SBP_source。"
    assert content["criteria"]["SBP"]["分类"] == "- [SBP] 原值。"


def test_compound_abbreviations():
    terms = "\n".join([
        "- 甘油三酯（TG）", "- 高密度脂蛋白胆固醇（HDL-C）",
        "- C反应蛋白（CRP）", "- 残余胆固醇炎症指数（RCII）",
        "- 甘油三酯葡萄糖指数（TyG）", "- 体质指数（BMI）",
        "- 收缩压（SBP）", "- HOMA胰岛β细胞功能指数（HOMA-β）",
        "- 非HDL-C与HDL-C比值（NHHR）",
        "- TyG与BMI乘积（TyG×BMI）",
    ])

    def project(summary, **fields):
        result = dict(summary=summary, definition_basis="", insight="", criteria_intro="",
                      criteria={}, references="", **fields)
        format_copy_abbreviations(result, terms)
        return result

    # Exact expected prose is independent of the source/generated equality check.
    summary = ("TG与HDL-C比值（TG/HDL-C）。常规CRP的RCII。"
               "残余胆固醇炎症指数（RCII；高敏CRP）。TyG与BMI乘积；TyG×BMI。")
    expected = ("甘油三酯（TG）与高密度脂蛋白胆固醇（HDL-C）比值（TG/HDL-C）。"
                "常规C反应蛋白（CRP）的残余胆固醇炎症指数（RCII）。"
                "RCII（高敏CRP）。甘油三酯葡萄糖指数（TyG）与体质指数（BMI）乘积；TyG×BMI。")
    result = project(summary)
    assert result["summary"] == expected, result["summary"]
    assert project("（SBP）及收缩压（SBP）。HOMA-β。")['summary'] == (
        "（收缩压（SBP））及SBP。HOMA胰岛β细胞功能指数（HOMA-β）。")
    assert project("CRP。残余胆固醇炎症指数（RCII；常规CRP）。RCII。")['summary'] == (
        "C反应蛋白（CRP）。残余胆固醇炎症指数（RCII；常规CRP）。RCII。")
    for text, missing in (
        ("甘油三酯与HDL-C比值（TG/HDL-C）", "TG"),
        ("乘积（TyG×BMI）", "TyG"),
        ("残余胆固醇炎症指数（RCII；常规CRP）", "CRP"),
        ("非HDL-C与HDL-C比值（NHHR）", "HDL-C"),
        ("NHHR。HDL-C。", "HDL-C"),
        ("TG×腰围", "TG"),
        ("腰围×TG", "TG"),
    ):
        rejects(lambda: project(text), f"首次缩写 {missing}")
    # All registered terms inside an earlier compound remain unintroduced.
    rejects(lambda: project("`TG/HDL-C`，随后TG/HDL-C"), "首次缩写 TG, HDL-C")
    assert project("TG。TG×腰围；腰围×TG。HDL-C。NHHR。")['summary'] == (
        "甘油三酯（TG）。TG×腰围；腰围×TG。高密度脂蛋白胆固醇（HDL-C）。非HDL-C与HDL-C比值（NHHR）。")
    assert project("TyG。BMI。TyG与BMI乘积（TyG×BMI）。TyG×BMI。")['summary'] == (
        "甘油三酯葡萄糖指数（TyG）。体质指数（BMI）。TyG×BMI。TyG×BMI。")
    rejects(lambda: project("TyG。TyG与BMI乘积（TyG×BMI）。"), "首次缩写 BMI")
    assert project("TyG。BMI。已定义TyG×BMI。")['summary'] == (
        "甘油三酯葡萄糖指数（TyG）。体质指数（BMI）。已定义TyG×BMI。")
    assert project("`TG/HDL-C` [TG](https://example.org/TG) [[meta:TG]] TG")['summary'] == (
        "`TG/HDL-C` [TG](https://example.org/TG) [[meta:TG]] 甘油三酯（TG）")


def test_tree_abbreviation_order(folder):
    terms = "- 收缩压（SBP）\n- 平均动脉压（MAP）"

    def project(summary, registered=terms, **fields):
        result = dict(summary=summary, definition_basis="", insight="", criteria_intro="",
                      criteria={}, references="")
        result.update(fields)
        format_copy_abbreviations(result, registered)
        return result

    # Exercise read_copy's actual summary parsing and result identity projection.
    summary = ("定义①血压。\n\n```tree 血压\n血压\n"
               "- [[result:SBP|收缩压（SBP）]] [[meta:mmHg]]\n```\n\n树后导读。")
    path = folder / "tree-abbreviations.md"
    path.write_text("## 摘要导读\n" + summary + "\n\n" + """## Criteria
### SBP
#### 定义
收缩压（SBP）
#### 定义逻辑
取 SBP 的有效读数。
#### 分类
- 连续数值，单位为 mmHg。
## 小book提示
本主题没有需要单独提示的主题级边界
## 术语
- 收缩压（SBP）
""", encoding="utf-8")
    record = {"definition_plan": [{"analysis_var": "SBP", "display_name": "收缩压（SBP）", "unit": "mmHg"}]}
    content = read_copy(path, ["SBP"], record, require_result_identity=True)
    assert content["canonical_summary"] == summary
    assert content["summary"] == summary.replace("收缩压（SBP）", "SBP")
    assert content["criteria"]["SBP"]["定义"] == "收缩压（SBP）"
    assert content["criteria"]["SBP"]["定义逻辑"] == "取 SBP 的有效读数。"
    assert [block["type"] for block in content["summary_blocks"]] == ["paragraph", "code_tree", "paragraph"]
    assert 'data-tree-variable="SBP">SBP<' in content["summary_blocks"][1]["role_html"]

    # A prose paragraph after a tree still precedes the tree for abbreviation use.
    tree = "```tree 血压\n血压\n- [[result:A|SBP]] [[meta:mmHg]]\n```"
    result = project(tree + "\n\nSBP 的后续摘要说明。")
    assert result["summary"] == tree + "\n\n收缩压（SBP） 的后续摘要说明。"

    # Trees keep their original order, labels, markers and separators.
    first = "```tree 第一棵\n血压\n- [[result:A|SBP]] [[meta:mmHg]]\n```"
    second = "~~~text 第二棵\n[[result:B|MAP]] [[meta:mmHg]]；SBP；MAP\n~~~~"
    summary = "导读。\n\n" + first + "\n\n树间叙述。\n\n" + second + "\n尾注。"
    result = project(summary, criteria={"A": {"定义": "SBP 的正文说明。"}})
    assert result["criteria"]["A"]["定义"] == "收缩压（SBP） 的正文说明。"
    assert result["summary"] == summary.replace("[[result:B|MAP]]", "[[result:B|平均动脉压（MAP）]]")
    result = project(first + "\n\n" + first)
    assert result["summary"] == first.replace("[[result:A|SBP]]", "[[result:A|收缩压（SBP）]]") + "\n\n" + first

    # The established fence types and indented legacy trees all retain raw layout.
    for opening, closing in (("```tree 血压", "```"), ("  ~~~text 旧树", "  ~~~~"),
                             ("~~~~plaintext 旧树", "~~~~~"), ("````", "`````")):
        tree = opening + "\r\n血压\r\n- [[result:A|SBP]] [[meta:mmHg]]\r\n" + closing + "\r\n"
        assert project(tree)["summary"] == tree.replace("[[result:A|SBP]]", "[[result:A|收缩压（SBP）]]")
        result = project(tree, references="SBP 的资料说明。")
        assert result["summary"] == tree
        assert result["references"] == "收缩压（SBP） 的资料说明。"
    indented = "导读。\n\n    血压\n    └─ [[result:A|SBP]] [[meta:mmHg]]\n\n尾注。"
    assert project(indented, references="SBP。")["summary"] == indented

    # Protected prose, classification and original questions do not introduce terms.
    protected = "`SBP` [SBP](https://example.org/SBP) https://example.org/SBP [[meta:SBP]] [[period:SBP]]"
    questions = [{"text": "SBP 原题", "condition": "SBP", "options": ["SBP"], "instructions": ["SBP"]}]
    summary = protected + "\n\n```text 旧树\n└─ [[result:A|SBP]] [[meta:SBP]]\n```"
    result = project(summary, criteria={"A": {"分类": "- [SBP] 原值。"}},
                     questionnaire={"一期": {"design": "原题展示。", "questions": copy.deepcopy(questions)}})
    assert result["summary"] == summary.replace("[[result:A|SBP]]", "[[result:A|收缩压（SBP）]]")
    assert result["criteria"]["A"]["分类"] == "- [SBP] 原值。"
    assert result["questionnaire"]["一期"]["questions"] == questions

    # Later prose may introduce compound dependencies; missing ones still fail.
    compound_terms = "- 甘油三酯葡萄糖指数（TyG）\n- 体质指数（BMI）\n- TyG与BMI乘积（TyG×BMI）"
    compound_tree = "```tree 乘积\n体型组合\n- [[result:A|TyG×BMI]] [[meta:无单位]]\n```"
    result = project(compound_tree, compound_terms,
                     criteria={"A": {"定义逻辑": "TyG 与 BMI 分别取已有结果。"}})
    assert result["summary"] == compound_tree
    assert result["criteria"]["A"]["定义逻辑"] == "甘油三酯葡萄糖指数（TyG） 与 体质指数（BMI） 分别取已有结果。"
    rejects(lambda: project(compound_tree, compound_terms,
                            criteria={"A": {"定义逻辑": "TyG 已有说明。"}}), "首次缩写 BMI")


def main():
    from check_reader_copy import format_category_label, format_copy_categories, summary_markup_errors, validate_summary_marks
    assert summary_markup_errors('只有数量，得到 **5** 个结果。')
    assert summary_markup_errors('得到生活质量总分。')
    assert not summary_markup_errors('“**总分**”由“**生活掌控**”等维度组成。')
    assert summary_markup_errors('“**总分**”以及 **未闭合')
    validate_summary_marks('**总分**，共 **5** 个', '<span data-summary-concept="true">总分</span>，共 <span data-summary-count="true">5</span> 个')
    rejects(lambda: validate_summary_marks('**总分**', '总分'), '总分')
    assert format_category_label("  less   than 1 ") == "Less than 1"
    assert format_category_label("with COPD") == "With COPD"
    assert format_category_label("  McDonald ") == "McDonald"
    fields = {"A": {"分类": "- [less than 1]：少于一次\n- [About usual]：照常"}}
    tree_source = "[[result:A|类别]] [[meta:（少于一次／照常）]]"
    assert format_copy_categories(fields, tree_source) == tree_source
    assert "[Less than 1]" in fields["A"]["分类"]
    binary = "[[result:A|类别]] [[meta:（0/1）]]"
    assert format_copy_categories(fields, binary) == binary
    rejects(lambda: format_copy_categories({"A": {"分类": "- [one]\n- [One]"}}, ""), "重名")
    rscript_categories = os.environ.get("RSCRIPT")
    if rscript_categories:
        template = (ROOT / "templates" / "public-r-dictionary.R").read_text(encoding="utf-8")
        function = template[template.index("format_category_values <-"):template.index("for (variable in analysis_vars)")]
        probe = function + '''
stopifnot(identical(format_category_values(c(" less   than 1 ", "with COPD", NA_character_)),
                    c("Less than 1", "With COPD", NA_character_)))
x <- ordered(c("low", NA), levels=c("low", "high"))
y <- format_category_values(x)
stopifnot(is.ordered(y), identical(levels(y), c("Low", "High")), is.na(y[2]))
stopifnot(inherits(try(format_category_values(c("one", "One")), silent=TRUE), "try-error"))
stopifnot(identical(format_category_values(c(NA_character_)), NA_character_))
'''
        run = subprocess.run([rscript_categories, "--vanilla", "-"], input=probe, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stdout + run.stderr
    fenced = "## 摘要导读\n```text 示例\n## 同名\n## 同名\n```\n## 材料\n```r\n## 同名\n## 同名\n```\n"
    parsed = sections(fenced, 2)
    assert list(parsed) == ["摘要导读", "材料"] and "## 同名" in parsed["摘要导读"]
    assert sections(fenced.replace("```", "~~~~"), 2) == {k:v.replace("```","~~~~") for k,v in parsed.items()}
    rejects(lambda: sections("## 正文\na\n## 正文\nb", 2), "文案重复栏目")
    base_questionnaire = "### 2011 年\n\n询问当前健康。\n\n#### DA001\n\n您的健康怎么样？\n\n- 1 好\n"
    expected = read_questionnaire_copy(base_questionnaire)
    mapping_note = "各个时期的变量名：2004 年 `JD111`；2006 年 `KD111`。"
    noted = read_questionnaire_copy(base_questionnaire + "\n" + mapping_note + "\n")["2011"]["questions"][0]
    assert noted["text"] == "您的健康怎么样？"
    assert noted["notes"] == [mapping_note]
    assert noted["instructions"] == []
    assert noted["options"] == expected["2011"]["questions"][0]["options"]
    for heading in ("**问卷设计**", "问卷设计", "#### 问卷设计"):
        assert read_questionnaire_copy(base_questionnaire.replace("询问当前健康。", heading + "\n\n询问当前健康。")) == expected
    changed = read_questionnaire_copy(base_questionnaire.replace("询问当前健康。", "#### 问卷设计变化\n\n询问当前健康。"))["2011"]
    assert changed["design_title"] == "问卷设计变化"
    assert changed["design"] == "询问当前健康。"
    assert [q["id"] for q in changed["questions"]] == ["DA001"]
    assert read_questionnaire_copy(base_questionnaire.replace("询问当前健康。", "问卷设计发生变化。"))["2011"]["design"] == "问卷设计发生变化。"
    rejects(lambda: read_questionnaire_copy(base_questionnaire.replace("询问当前健康。", "**问卷设计**")), "缺少时期设计说明")
    grouped = base_questionnaire.replace("#### DA001", "#### ADL上游问题\n\n##### DA001") + "\n#### ADL原始问题\n\n##### DA002\n\n第二道题。\n\n选项与 DA001 相同。\n"
    parsed = read_questionnaire_copy(grouped)["2011"]
    assert [q["group"] for q in parsed["questions"]] == ["ADL上游问题", "ADL原始问题"]
    assert parsed["questions"][1]["options"] == []
    modules = grouped.replace("ADL上游问题", "身体活动").replace("ADL原始问题", "日常生活活动")
    assert [q["group"] for q in read_questionnaire_copy(modules)["2011"]["questions"]] == ["身体活动", "日常生活活动"]
    rejects(lambda: read_questionnaire_copy(grouped.replace("选项与 DA001", "选项与 DA999")), "前面已展示")
    rejects(lambda: read_questionnaire_copy(grouped.replace("选项与 DA001", "选项与 DA002")), "前面已展示")
    rejects(lambda: read_questionnaire_copy(grouped + "\n- 1 好\n"), "引用选项与单题选项重复")
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        test_abbreviation_order(folder)
        test_compound_abbreviations()
        test_tree_abbreviation_order(folder)
        path = folder / "文案.md"
        original = (ROOT / "tests/fixtures/writing-inputs" / "reader-copy.md").read_text(encoding="utf-8")
        legacy = original.replace('①“**是否发生跌倒**”和②“**跌倒次数**”两个变量',
                                  '“**是否发生跌倒**”和“**跌倒次数**”两个变量')
        assert original != legacy
        # Historical comparison keeps its original semantics even with a known variable list.
        from legacy_delivery_checks import text_update_changes
        path.write_text(legacy, encoding="utf-8")
        legacy_content = read_copy(path, ["fall_status", "fall_count"])
        assert legacy_content["summary"]
        assert compare_content(legacy_content, copy.deepcopy(legacy_content), source=True)["ok"]
        changed_path = folder / "changed.md"
        changed_path.write_text(legacy.replace("问卷所问时间内的跌倒情况", "所问时期的跌倒情况"), encoding="utf-8")
        assert text_update_changes(path, changed_path, {}, ["fall_status", "fall_count"]) == ["summary"]
        note = folder / "note.md"
        note.write_text(render_note(legacy_content), encoding="utf-8")
        rejects(lambda: validate_note(path, note, analysis_vars=["fall_status", "fall_count"]), "摘要最终变量编号")
        record = folder / "record.json"
        record.write_text(json.dumps({"approved_analysis_vars": ["fall_status", "fall_count"]}), encoding="utf-8")
        for arguments in (["--analysis-vars", "fall_status,fall_count"], ["--record", str(record)]):
            run = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts/check_reader_copy.py"), "--copy", str(path), *arguments],
                                 capture_output=True, text=True, encoding="utf-8")
            assert run.returncode != 0 and "摘要最终变量编号" in run.stdout, run.stdout + run.stderr
        for summary in ("①甲、②乙", "[[序号:1]]甲、2\u20dd乙"):
            validate_summary_numbers(summary, 2)
        for summary in ("甲、乙", "①甲、乙", "②乙、①甲", "①甲、①乙", "①甲、②乙、③丙"):
            rejects(lambda: validate_summary_numbers(summary, 2), "摘要最终变量编号")
        validate_summary_numbers("①甲、②乙，2011 年，x=1+2，`③`。[链接](https://example.org/③)\n\n```text\n③树\n```", 2)
        large = "".join(chr(0x2460 + i) for i in range(20))
        large += "".join(chr(0x3251 + i) for i in range(15))
        large += "".join(chr(0x32b1 + i) for i in range(15))
        large += "51\u20dd" + "".join(f"[[序号:{n}]]" for n in range(52, 133))
        validate_summary_numbers(large, 132)
        rejects(lambda: validate_summary_numbers(large.replace("[[序号:100]]", ""), 132), "摘要最终变量编号")
        path.write_text(original, encoding="utf-8")
        content = read_copy(path, ["fall_status", "fall_count"])
        assert "注意点" not in content["criteria"]["fall_status"]
        assert not content["insight"]
        assert compare_content(content, copy.deepcopy(content))["ok"]
        note = folder / "note.md"
        note.write_text(render_note(content), encoding="utf-8")
        assert validate_note(path, note)["ok"]

        # Unit suffixes and legacy result names can contain dots. Preserve them exactly; keep
        # rejecting prose headings, renamed results and changed result order.
        dotted = original.replace("fall_status", "Lab_value_ng.ml")
        path.write_text(dotted, encoding="utf-8")
        dotted_content = read_copy(path, ["Lab_value_ng.ml", "fall_count"])
        assert list(dotted_content["criteria"]) == ["Lab_value_ng.ml", "fall_count"]
        note.write_text(render_note(dotted_content), encoding="utf-8")
        assert validate_note(path, note)["ok"]
        rejects(lambda: read_copy(path, ["Lab_value_ng_ml", "fall_count"]), "变量或顺序不一致")
        rejects(lambda: read_copy(path, ["fall_count", "Lab_value_ng.ml"]), "变量或顺序不一致")
        path.write_text(dotted.replace("### Lab_value_ng.ml", "### `Lab_value_ng.ml`"), encoding="utf-8")
        assert list(read_copy(path)["criteria"]) == ["Lab_value_ng.ml", "fall_count"]
        # Current names retain unit scales, conventional case and time suffixes.
        for name in ("JY_HDL_mg.dl", "JY_WBC_1e9.l", "JY_RBC_1e12.l",
                     "JY_HbA1c_p", "ZS_TyG_BMI", "Sleep_aid_2w", "Sleep_onset_freq"):
            path.write_text(original.replace("fall_status", name), encoding="utf-8")
            named = read_copy(path, [name, "fall_count"])
            assert list(named["criteria"]) == [name, "fall_count"]
            note.write_text(render_note(named), encoding="utf-8")
            assert validate_note(path, note)["ok"]
            rejects(lambda: read_copy(path, [name + "_changed", "fall_count"]), "变量或顺序不一致")
        for invalid in ("1value", "value label", "value-name", "value/units"):
            path.write_text(original.replace("### fall_status", "### " + invalid), encoding="utf-8")
            rejects(lambda: read_copy(path), "Criteria 应按实际分析变量逐项列出")
        path.write_text(original, encoding="utf-8")

        # Correct formatting differences pass, while actual content loss fails.
        styled = copy.deepcopy(content)
        styled["summary"] = styled["summary"].replace("**是否发生跌倒**", "<strong>是否发生跌倒</strong>")
        assert compare_content(content, styled, source=True)["ok"]
        rejects(lambda: require_equal("`x<a`", "`x<b`", "comparison"), "comparison")
        rejects(lambda: criteria_fields('<div data-criteria-heading="true">定义</div><div data-criteria-item="true">description</div><p>缺失全部记为零</p>'), "未归入栏目")
        for field in ("summary", "references"):
            bad = copy.deepcopy(content)
            bad[field] = ""
            rejects(lambda: compare_content(content, bad), field)
        bad = copy.deepcopy(content)
        bad["insight"] = "Extra summary invented in R."
        rejects(lambda: compare_content(content, bad), "insight")
        for field in ("定义", "定义逻辑", "分类"):
            bad = copy.deepcopy(content)
            del bad["criteria"]["fall_status"][field]
            note.write_text(render_note(bad), encoding="utf-8")
            rejects(lambda: validate_note(path, note), "栏目丢失")
        bad = copy.deepcopy(content)
        bad["criteria"]["fall_status"]["分类"] = "- [1] 否\n- [0] 是"
        rejects(lambda: compare_content(content, bad), "分类")
        rejects(lambda: read_copy(path, ["fall_count", "fall_status"]), "顺序")
        for field in ("定义", "定义逻辑", "分类"):
            path.write_text(original.replace(f"#### {field}\n", "", 1), encoding="utf-8")
            rejects(lambda: read_copy(path), field)
        path.write_text(original.replace("### fall_count", "#### 注意点\n\n此变量不能表示伤害严重程度。\n\n### fall_count"), encoding="utf-8")
        with_note = read_copy(path)
        assert "注意点" in with_note["criteria"]["fall_status"]
        bad = copy.deepcopy(with_note)
        del bad["criteria"]["fall_status"]["注意点"]
        rejects(lambda: compare_content(with_note, bad), "栏目丢失")

        path.write_text(original.replace("① 回答“是”记为[1]，回答“否”记为[0]。", "① 当`raw_a[1]<a`时保留缺失。"), encoding="utf-8")
        rscript = os.environ.get("RSCRIPT")
        if not rscript:
            raise RuntimeError("RSCRIPT is required for the real reader-loader forward test")
        script = folder / "forward.R"
        script.write_text('''
root <- Sys.getenv("DBCODEBOOK_DEFINITION_SKILL_ROOT")
source(file.path(root, "scripts", "summary_fact_helpers.R"), encoding="UTF-8")
source(file.path(root, "scripts", "render_definition_bundle.R"), encoding="UTF-8")
copy <- read_definition_copy(c("fall_status", "fall_count"))
stopifnot(is.null(copy$summary_selection))
stopifnot(grepl("<code>raw_a[1]&lt;a</code>", copy$criteria$fall_status, fixed=TRUE))
actual <- list(summary=render_summary_entry_paragraph(copy$summary_entry, "#A33842"),
               criteria=copy$criteria, insight="", references=tail(copy$reference_lines, 1))
definition_copy_check(source=actual)
# Native circles, legacy composite circles and explicit large ordinals share
# rendering without affecting code, links, questionnaire or Criteria numbering.
markers <- "① ㊿ 51\\u20dd [[序号:100]] [[序号:132]]"
badges <- summary_render_number_badges(paste0(markers, '<code>①</code><a href="/①">link</a>'))
stopifnot(all(vapply(c("1","50","51","100","132"), function(n)
  grepl(paste0('data-summary-number="',n,'"'),badges,fixed=TRUE), logical(1))),
  grepl('<code>①</code>',badges,fixed=TRUE), grepl('href="/①"',badges,fixed=TRUE),
  grepl('font-size:0.5em',badges,fixed=TRUE),
  grepl('vertical-align:middle;',badges,fixed=TRUE),
  !grepl('vertical-align:-',badges,fixed=TRUE))
writeLines(badges, "number-badges.html", useBytes=TRUE)
bad <- actual
bad$criteria$fall_status <- criteria_block(criteria_heading("定义"), criteria_item("only one field"))
failed <- tryCatch({definition_copy_check(source=bad); FALSE}, error=function(e) TRUE)
stopifnot(failed)
failed <- tryCatch({render_definition_bundle(analysis_vars=c("fall_status", "fall_count"),
  criteria=bad$criteria, summary_entry=copy$summary_entry, summary_insight_items=NULL,
  reference_lines=copy$reference_lines); FALSE}, error=function(e) grepl("Criteria", conditionMessage(e)))
stopifnot(failed)
rows <- vapply(names(copy$criteria), function(v) paste0('<tr><td class="plain-cell">',v,
 '</td><td>',copy$criteria[[v]],'</td><td>distribution</td></tr>'), character(1))
text <- c("## 摘要导读", actual$summary, "## 定义",
 '<table><tr><th>Definition</th><th>Criteria</th><th>detail</th></tr>', rows, '</table>',
 copy$reference_lines, "## 材料")
writeLines(text, "note.md", useBytes=TRUE)
definition_copy_check(note="note.md")
cat("R_COPY_FORWARD_PASS\\n")
''', encoding="utf-8")
        env = {**os.environ, "DBCODEBOOK_DEFINITION_SKILL_ROOT": str(ROOT),
               "DBCODEBOOK_DEFINITION_PYTHON": sys.executable}
        for key in ("LANG", "LC_ALL", "LC_CTYPE"):
            env.pop(key, None)
        run = subprocess.run([rscript, "--vanilla", "--encoding=UTF-8", str(script)], cwd=folder,
                             env=env, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stdout + run.stderr
        assert "R_COPY_FORWARD_PASS" in run.stdout
        assert validate_note(path, note)["ok"]
        from check_reader_copy import visible_markup, summary_number_tokens
        badges = (folder / "number-badges.html").read_text(encoding="utf-8")
        assert visible_markup(badges) == "[[序号:1]] [[序号:50]] [[序号:51]] [[序号:100]] [[序号:132]]①link\n"
        assert summary_number_tokens("①㊿51\u20dd") == "[[序号:1]][[序号:50]][[序号:51]]"
        rejects(lambda: visible_markup(badges.replace('data-summary-number="100"', 'data-summary-number="101"')), "可见数字")
        # Neither dropping nor changing an ordinal may pass the text comparison.
        requires = summary_number_tokens("①甲、51\u20dd乙")
        rejects(lambda: require_equal(requires, "[[序号:1]]甲、[[序号:52]]乙", "summary"), "不一致")
        rejects(lambda: require_equal(requires, "[[序号:1]]甲、乙", "summary"), "不一致")
        # Exercise the same dotted name through the real Python -> R loader,
        # source comparison and rendered-note comparison, without renaming it.
        path.write_text(path.read_text(encoding="utf-8").replace("fall_status", "Lab_value_ng.ml"), encoding="utf-8")
        script.write_text(script.read_text(encoding="utf-8").replace("fall_status", "Lab_value_ng.ml"), encoding="utf-8")
        run = subprocess.run([rscript, "--vanilla", "--encoding=UTF-8", str(script)], cwd=folder,
                             env=env, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stdout + run.stderr
        assert "R_COPY_FORWARD_PASS" in run.stdout
        assert validate_note(path, note)["ok"]
        assert "Lab_value_ng.ml" in note.read_text(encoding="utf-8")
        questionnaire_copy = (ROOT / "tests/fixtures/writing-inputs/questionnaire-copy.md").read_text(encoding="utf-8")
        # Exercise the accepted heading through the actual R loader and renderer.
        questionnaire_copy = questionnaire_copy.replace("### 2011年\n", "### 2011年\n\n#### 问卷设计变化\n", 1)
        questionnaire_copy += "\n\n" + mapping_note + "\n"
        assert "#### 问卷设计变化" in questionnaire_copy
        path.write_text(original + "\n\n" + questionnaire_copy, encoding="utf-8")
        questionnaire_script = folder / "questionnaire.R"
        questionnaire_script.write_text('''
root <- Sys.getenv("DBCODEBOOK_DEFINITION_SKILL_ROOT")
source(file.path(root, "scripts", "summary_fact_helpers.R"), encoding="UTF-8")
source(file.path(root, "scripts", "render_definition_bundle.R"), encoding="UTF-8")
copy <- read_definition_copy(c("fall_status", "fall_count"))
actual <- list(summary=render_summary_entry_paragraph(copy$summary_entry, "#A33842"),
  criteria=copy$criteria, insight="", references=tail(copy$reference_lines, 1),
  questionnaire=render_summary_selection_paragraph(copy$summary_selection, "#A33842"))
definition_copy_check(source=actual)
rows <- vapply(names(copy$criteria), function(v) paste0('<tr><td>',v,
 '</td><td>',copy$criteria[[v]],'</td><td>distribution</td></tr>'), character(1))
writeLines(c("## 摘要导读",actual$summary,actual$questionnaire,"## 定义",
 '<table><tr><th>Definition</th><th>Criteria</th><th>detail</th></tr>',rows,'</table>',
 copy$reference_lines,"## 材料"),"questionnaire_note.md",useBytes=TRUE)
definition_copy_check(note="questionnaire_note.md")
cat("QUESTIONNAIRE_COPY_FORWARD_PASS\\n")
''', encoding="utf-8")
        run = subprocess.run([rscript, "--vanilla", "--encoding=UTF-8", str(questionnaire_script)],
                             cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stdout + run.stderr
        assert "QUESTIONNAIRE_COPY_FORWARD_PASS" in run.stdout
        generated = folder / "questionnaire_note.md"
        assert validate_note(path, generated)["ok"]
        rendered = generated.read_text(encoding="utf-8")
        mapping_markup = mapping_note.replace('`JD111`', '<code>JD111</code>').replace('`KD111`', '<code>KD111</code>')
        assert re.search(r'<span[^>]*data-summary-question-detail-role="instruction"[^>]*font-size:0\.72em;[^>]*>' + re.escape(mapping_markup) + r"</span>", rendered)
        assert "#### 问卷设计变化" not in rendered
        assert rendered.count("问卷设计变化") == 1
        note_at = rendered.index(mapping_markup)
        # Note is inside its question, before that question's options.
        question_at = rendered.rfind('data-summary-selection-line="true"', 0, note_at)
        assert rendered.find('data-summary-question-option="true"', question_at) > note_at
        generated.write_text(rendered.replace("问卷设计变化", "问卷设计"), encoding="utf-8")
        rejects(lambda: validate_note(path, generated), "问卷")
        generated.write_text(rendered, encoding="utf-8")
        generated.write_text(generated.read_text(encoding="utf-8").replace("跳至 Q002", "跳至 Q999"), encoding="utf-8")
        rejects(lambda: validate_note(path, generated), "问卷")
        # Real template -> Python parser -> R renderer -> copy fidelity check.
        template = (ROOT / "templates/reader-copy.md").read_text(encoding="utf-8")
        adl = template.split("**分期问卷的展示格式**", 1)[1].split("```markdown", 1)[1].split("```", 1)[0]
        path.write_text(original + "\n\n" + adl, encoding="utf-8")
        run = subprocess.run([rscript, "--vanilla", "--encoding=UTF-8", str(questionnaire_script)],
                             cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stdout + run.stderr
        rendered = generated.read_text(encoding="utf-8")
        assert validate_note(path, generated)["ok"]
        assert rendered.count("ADL上游问题") == 1 and rendered.count("ADL原始问题") == 1
        assert rendered.count('data-summary-question-option="true"') == 17
        assert "选项与 <code>DB001</code> 相同。" not in rendered
        assert rendered.count("下列题目选项与 DB001 相同。") == 1
        # A dropped group title must not escape the same full-text check.
        generated.write_text(rendered.replace("ADL上游问题", ""), encoding="utf-8")
        rejects(lambda: validate_note(path, generated), "问卷")
        # Module names are authored headings, not special parser keywords.
        path.write_text((original + "\n\n" + adl).replace("ADL上游问题", "身体活动").replace("ADL原始问题", "日常生活活动"), encoding="utf-8")
        run = subprocess.run([rscript, "--vanilla", "--encoding=UTF-8", str(questionnaire_script)],
                             cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stdout + run.stderr
        assert validate_note(path, generated)["ok"]
        rendered_modules = generated.read_text(encoding="utf-8")
        assert rendered_modules.count("身体活动</") == 1
        numeric_questions = ('## 问卷\n\n### 核实项目\n\n#### 2011 年\n\n##### 问卷设计\n\n两题分别作答。\n\n'
            '##### 12\n\n第一项回答？\n\n- 0 否\n- 1 是\n\n14 的选项与 12 相同。\n\n'
            '##### 14\n\n第二项回答？\n')
        path.write_text(original + "\n\n" + numeric_questions, encoding="utf-8")
        run = subprocess.run([rscript, "--vanilla", "--encoding=UTF-8", str(questionnaire_script)],
                             cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stdout + run.stderr
        assert validate_note(path, generated)["ok"]
        numeric_markup = generated.read_text(encoding="utf-8")
        assert numeric_markup.count('data-summary-question-option="true"') == 2
        assert "14 的选项与 12 相同。" in numeric_markup
    print("READER_COPY_TESTS_PASS: copy, actual R inputs, rendered output, optional notes, missing fields, extra insight, order, values")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
