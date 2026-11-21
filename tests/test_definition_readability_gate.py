from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from test_reader_copy import render_note

FIXTURE_QUESTION = "过去一年，您或您的配偶从父母那里得到过经济支持吗？"
FIXTURE_CONTENT = {
    "summary": f"问卷询问：\"{FIXTURE_QUESTION}\"这道题用于判断①**家庭是否从父母获得支持**。",
    "criteria": {"support_status": {
        "定义": "家庭在过去一年是否从父母获得经济支持。",
        "定义逻辑": "回答是记为[1]，回答否记为[0]；没有回答保留缺失。",
        "分类": "- [1] 是\n- [0] 否",
    }},
    "insight": "",
    "references": "问卷用于确定调查对象和提问时间。",
}


def write_codebook(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="data" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Variable</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>support_status</t></is></c></row></sheetData></worksheet>')


REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER_PATH = REPO_ROOT / "scripts" / "check_definition_readability.py"


def load_checker():
    spec = importlib.util.spec_from_file_location(
        "check_definition_readability_for_test", CHECKER_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to load check_definition_readability.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def complete_impact(checker, formal: Path, process: Path) -> None:
    checker.initialize_impact(process, "025")
    copy = formal / checker.READER_COPY_NAME
    question = FIXTURE_QUESTION
    copy.write_text(
        "## 摘要导读\n"
        f"问卷询问：\"{question}\"这道题用于判断①**家庭是否从父母获得支持**。\n\n"
        "## Criteria\n### support_status\n#### 定义\n家庭在过去一年是否从父母获得经济支持。\n\n"
        "#### 定义逻辑\n回答是记为[1]，回答否记为[0]；没有回答保留缺失。\n\n"
        "#### 分类\n- [1] 是\n- [0] 否\n\n"
        "## 小book提示\n本主题没有需要单独提示的主题级边界\n\n"
        "## 参考资料说明\n问卷用于确定调查对象和提问时间。\n",
        encoding="utf-8",
    )
    impact_path = process / checker.IMPACT_NAME
    impact = checker.json.loads(impact_path.read_text(encoding="utf-8"))
    impact["schema_version"] = 2
    impact["surfaces"] = [{"name": n, "label": label} for n, label in checker.REQUIRED_IMPACT_SURFACES]
    impact["status"] = checker.IMPACT_PASS_STATUS
    impact["reviewed_at"] = "2026-08-12T03:00:00+08:00"
    impact["reviewer"] = "definition change reviewer"
    impact["change_summary"] = (
        "新增父母支持定义变量，并同步调整综合支持的组成和跨期解释范围。"
    )
    impact["changed_dimensions"] = [
        "variable_set",
        "questionnaire_scope",
        "public_r",
    ]
    impact["question_groups"] = [
        {
            "name": "从父母获得经济支持",
            "periods": ["2011"],
            "respondent": "家庭问卷答题人与配偶",
            "official_source": "2011 年官方家户问卷，第 48 页",
            "question_mode": "verified_quote",
            "question_text": question,
            "paraphrase_reason": "",
            "definition_use": "用于判断家庭是否从父母获得支持",
            "draft_location": "摘要导读 > 2011 年",
            "result": "pass",
        }
    ]
    for surface in impact["surfaces"]:
        surface["result"] = "pass"
        surface["evidence"] = (
            f"已核对 {surface['label']}，并记录本次变更的实际影响和同步结果。"
        )
    checker.write_json(impact_path, impact)


def initialize_fixture_audit(checker, formal, process, topic, files, **kwargs):
    # Only an audit handoff fixture; real generation is verified in other tests.
    source = process / checker.SOURCE_RECORD_NAME
    if not source.exists():
        checker.write_json(source, {"schema_version": 1})
    from result_check_binding import make_binding
    checker.write_json(process / checker.RESULT_CHECK_NAME, {
        "ok": True, "scope": "complete", "status": "MACHINE_CHECK_PASS",
        "checks": [{"ok": True, "check": "isolated audit fixture"}],
        "artifacts": {name: checker.sha256_file(formal / name) for name in files.values()},
        "source_sha256": checker.sha256_file(source),
        "checker_sha256": checker.sha256_file(REPO_ROOT / "scripts/check_definition_output.py"),
        "checker_binding": make_binding(),
    })
    result = checker.initialize_audit(formal, process, topic, files, **kwargs)
    audit_path = process / checker.AUDIT_NAME
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    audit.update(schema_version=6, status="DRAFT", reviewer="", review_scope="", unresolved_issues=[], scopes=[
        {"name": name, "label": label, "result": "pending", "evidence": "", "findings": [],
         **({"code_walkthrough": []} if name == "public_r_comments" else {})}
        for name, label in checker.REQUIRED_SCOPES
    ])
    checker.write_json(audit_path, audit)
    return result


def complete_audit(checker, audit_path: Path) -> None:
    audit = checker.json.loads(audit_path.read_text(encoding="utf-8"))
    audit["status"] = checker.PASS_STATUS
    audit["reviewer"] = "definition task full-text pass"
    audit["review_scope"] = (
        "本次查看最终摘要及段落衔接；定义、问卷和公开 R 沿用绑定未变的执行结论。"
    )
    for scope in audit["scopes"]:
        scope["result"] = "pass"
        scope["evidence"] = f"已逐段核对 {scope['label']}，当前表述可以独立理解。"
        if scope["name"] == "public_r_comments":
            scope["code_walkthrough"] = [
                {
                    "location": "读取原始数据并检查回答",
                    "input": "问卷原始回答和原始金额列",
                    "action": "先用 table 查看回答，再按问卷编码逐项转换",
                    "output": "含义明确的中间变量",
                    "plain_paraphrase": "先看清原始答案，再把每种答案翻译成分析值。",
                    "result": "pass",
                },
                {
                    "location": "生成定义变量并保存结果",
                    "input": "已经整理好的中间变量",
                    "action": "按照 Criteria 合并并生成最终定义结果",
                    "output": "正式分析表和变量字典",
                    "plain_paraphrase": "把前面整理好的答案按规则合成最终变量。",
                    "result": "pass",
                },
            ]
    audit["scopes"][0]["findings"] = [
        {
            "location": "摘要第一段",
            "problem": "来源和结果之间缺少衔接",
            "resolution": "补充先定义什么、再说明来源组成的过渡句",
        }
    ]
    checker.write_json(audit_path, audit)


def complete_reader_review(
    checker,
    formal: Path,
    process: Path,
    reviewer: str = "ordinary reader task",
) -> None:
    review_path = process / checker.READER_REVIEW_NAME
    review = checker.json.loads(review_path.read_text(encoding="utf-8"))
    note_path = formal / review["note"]["path"]
    note_text = note_path.read_text(encoding="utf-8-sig")
    sources = {
        item["name"]: checker.normalized_visible_text(item["review_text"])
        for item in checker.reader_review_block_sources(note_text)
    }
    review["status"] = checker.READER_REVIEW_PASS_STATUS
    review["reviewed_at"] = "2026-08-12T04:00:00+08:00"
    review["reviewer"] = reviewer
    review["reader_only_confirmation"] = (
        "我只阅读最终笔记的可见文字，没有先看代码、数据、探索记录或作者说明。"
    )
    for block in review["blocks"]:
        source = sources[block["name"]]
        block["result"] = "pass"
        block["original_excerpt"] = source[: min(40, len(checker.first_complete_sentence(source)))]
        block["plain_paraphrase"] = (
            f"这段 {block['label']} 说明调查具体问了什么，以及这些回答最后怎样变成分析变量。"
        )
        block["who_when_what"] = (
            f"答题人在相应调查时期阅读 {block['name']}，项目据此生成对应的分析结果。"
        )
        block["possible_confusion"] = (
            "读者可能分不清调查原题和项目后续处理之间的关系。"
        )
        block["resolution"] = (
            "当前文字已经分别交代原题、适用条件和最终处理。"
        )
    checker.write_json(review_path, review)


def expect_failure(action, contains: str) -> None:
    try:
        action()
    except ValueError as error:
        assert contains in str(error), str(error)
    else:
        raise AssertionError(f"Expected failure containing: {contains}")


def sync_command(formal: Path, process: Path, *, ok: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [sys.executable, str(CHECKER_PATH), "verify-ready", "--formal-dir", str(formal),
         "--process-dir", str(process), "--topic-id", "025", "--start-sync",
         "--database", "charls", "--topic-name", "家庭支持",
         "--website-title", "025 CHARLS — 家庭支持（Family Support）",
         "--post-id", "221", "--base-url", "http://localhost:8000"],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )
    assert (result.returncode == 0) == ok, result.stderr or result.stdout
    return result


def prepare_sync_command(formal: Path, process: Path) -> subprocess.CompletedProcess[str]:
    subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "execution_report.py"), "website-prepare",
         "--process-dir", str(process), "--database", "charls", "--topic-id", "025",
         "--topic-name", "家庭支持"],
        check=True, capture_output=True,
    )
    result = subprocess.run(
        [sys.executable, str(CHECKER_PATH), "verify-ready", "--formal-dir", str(formal),
         "--process-dir", str(process), "--topic-id", "025",
         "--database", "charls", "--topic-name", "家庭支持",
         "--website-title", "025 CHARLS — 家庭支持（Family Support）",
         "--post-id", "221", "--base-url", "http://localhost:8000"],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 0, result.stderr or result.stdout
    return result


def check_repeated_output_scope():
    from argparse import Namespace
    import hashlib
    import check_definition_output as output

    with tempfile.TemporaryDirectory(prefix="output_scope_") as tmp:
        root = Path(tmp)
        formal, process = root / "formal", root / "process"
        formal.mkdir()
        process.mkdir()
        source = process / "definition_search_record.json"
        source.write_text('{"database":"nhanes"}', encoding="utf-8")
        options = dict.fromkeys(output.OUTPUT_OPTIONS)
        options.update(db="nhanes", complete=True, raw_vars="original_a",
                       analysis_vars="defined_a", check_summary_facts=True,
                       require_log_exit_code=True, max_md=1)
        record = {"ok": False, "formal_dir": str(formal.resolve()),
                  "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest().upper(),
                  "check_options": options}
        path = process / "chosen_check.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        # The explicitly selected report wins over an older default report.
        (process / "result_check.json").write_text("{}", encoding="utf-8")
        args = Namespace(formal_dir=formal, process_dir=process, repeat=path)
        output.repeat_options(args)
        assert args.raw_vars == "original_a" and args.analysis_vars == "defined_a"
        assert args.check_summary_facts and args.require_log_exit_code
        # A previous failure supplies only scope, not a pass or saved result.
        assert not hasattr(args, "ok") and not hasattr(args, "checks")
        original = source.read_bytes()
        source.write_text('{"database":"elsa"}', encoding="utf-8")
        expect_failure(lambda: output.repeat_options(args), "Source plan changed")
        source.write_bytes(original)
        args.formal_dir = root / "other"
        expect_failure(lambda: output.repeat_options(args), "different formal directory")
        args.formal_dir = formal
        record.pop("check_options")
        path.write_text(json.dumps(record), encoding="utf-8")
        expect_failure(lambda: output.repeat_options(args), "no complete check options")


def check_website_prepare_identity():
    checker = load_checker()
    with tempfile.TemporaryDirectory(prefix="website_identity_") as tmp:
        root = Path(tmp)
        note = root / "note.md"
        note.write_text("正文", encoding="utf-8")
        upload = {"note": str(note), "body_check": {}, "attachments": []}
        title = "NHANES — 甲状腺、性激素及炎症相关检测（Tests）"
        page = {"ok": True, "status": "WEBSITE_EDITOR_READY", "authenticated": True,
                "create": False, "post_id": "110", "edit_id": "318",
                "url": "http://localhost:8000/nodes/edit/318/",
                "category": "NHANES", "title": title}
        def action(prepared=page, **kwargs):
            return checker.build_cua_sync_action(
                upload, "http://localhost:8000", "110", "NHANES", "030",
                "甲状腺性激素炎症", website_prepare=prepared, **kwargs)

        result = action()
        payload = result["payload"]
        assert payload["edit_url"] == page["url"]
        assert payload["identity_title_exact"] == title
        assert payload["identity_title_parts"] == [title]
        assert payload["desired_title"] == title
        assert payload["expected_title_parts"] == [title]
        changed = "NHANES — 新标题（New Title）"
        renamed = action(website_title=changed)["payload"]
        assert renamed["identity_title_exact"] == title
        assert renamed["expected_title_parts"] == [changed]
        assert renamed["desired_title"] == changed
        helper = result["preload_script"].split("async function verifyPreparedIdentity", 1)[1].split("async function syncDbCodeBookPost", 1)[0]
        node = shutil.which("node")
        if node:
            fixture = r'''const assert = require('node:assert/strict');
async function verifyPreparedIdentity HELPER
let state = {title:'old', category:'NHANES', editor:true, button:'更新文章'};
const payload = {identity_title_exact:'old', identity_category:'NHANES', edit_url:'http://site/edit/318/'};
const tab = {url:async () => payload.edit_url, playwright:{locator:() => ({waitFor:async () => {}}), evaluate:async () => state}};
(async () => {
  await verifyPreparedIdentity(tab, payload);
  state = {...state, title:'changed'};
  await assert.rejects(verifyPreparedIdentity(tab, payload), /标题/);
  state = {...state, title:'old', category:'CHARLS'};
  await assert.rejects(verifyPreparedIdentity(tab, payload), /数据库/);
})().catch(error => {console.error(error); process.exitCode=1;});'''.replace('HELPER', helper)
            subprocess.run([node, '-e', fixture], check=True)
        else:
            raise RuntimeError('Node.js required for website identity fixture')
        for key, value in (("post_id", "111"), ("edit_id", "319"),
                           ("url", "http://wrong:8000/nodes/edit/318/"),
                           ("category", "CHARLS"), ("authenticated", False),
                           ("status", "WEBSITE_PREPARE_INCOMPLETE")):
            expect_failure(lambda: action(dict(page, **{key: value})), "Website preparation")
        expect_failure(lambda: action(edit_id="319"), "Website preparation")
        expect_failure(lambda: action(website_title="CHARLS — 错误"), "must contain")
        expect_failure(lambda: checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "NHANES", "030", "甲状腺",
            "NHANES — 甲状腺", create=True, directory_tag="实验室", website_prepare=page),
            "only supported for existing")


def main() -> int:
    checker = load_checker()
    check_repeated_output_scope()
    check_website_prepare_identity()
    with tempfile.TemporaryDirectory(prefix="readability_gate_") as tmp:
        root = Path(tmp)
        formal = root / "formal"
        process = root / "process"
        formal.mkdir()
        files = {
            "note": "note.md",
            "public_r": "define.R",
            "analysis_db": "analysis_db.xlsx",
            "analysis_codebook": "analysis_codebook.xlsx",
        }
        for role, name in files.items():
            content = (
                render_note(FIXTURE_CONTENT)
                if role == "note"
                else f"fixture for {role}\n"
            )
            if role == "note":
                content += "\U0001f4d6\n"
                (formal / name).write_text(content, encoding="utf-8-sig", newline="\r\n")
            else:
                (formal / name).write_text(content, encoding="utf-8")
        write_codebook(formal / files["analysis_codebook"])

        questionnaire_formal = root / "questionnaire-formal"
        questionnaire_process = root / "questionnaire-process"
        questionnaire_formal.mkdir()
        questionnaire_process.mkdir()
        questionnaire_note = questionnaire_formal / "note.md"
        questionnaire_note.write_text(
            '<section class="raw-source-period" data-raw-source-period="2011" '
            'data-label="2011 年">'
            '<div data-summary-period-note="true">'
            '<div data-summary-period-note-title="true">问卷设计</div>'
            '本期询问上周工作情况。</div>'
            '<span data-summary-questionnaire-line="true">'
            '<strong data-summary-question-id="true">FA002</strong> '
            '上周您工作了至少一个小时吗？'
            '<span data-summary-question-detail="true">'
            '<span data-summary-question-option="true">1 是</span>'
            '<span data-summary-question-instruction="true">→ 跳至 FB001</span>'
            '</span>'
            '<span data-summary-question-option="true">2 否</span>'
            '</span></section>',
            encoding="utf-8",
        )
        source_record = {
            "schema_version": 6,
            "questionnaire_evidence": [
                {
                    "question_id": "FA002",
                    "question_text": "上周您工作了至少一个小时吗？",
                    "response_type": "closed_options",
                    "options": [
                        {"value": "1", "label": "是"},
                        {"value": "2", "label": "否"},
                    ],
                    "skip_logic": [{"when": "1 是", "destination": "FB001"}],
                    "periods": ["2011"],
                    "rendered_in_copy": True,
                    "copy_locator": "文案.md > 摘要导读 > 2011 年",
                }
            ],
        }
        checker.write_json(
            questionnaire_process / checker.SOURCE_RECORD_NAME,
            source_record,
        )
        questionnaire_result = checker.validate_questionnaire_rendering(
            questionnaire_formal,
            questionnaire_process,
            questionnaire_note.name,
        )
        assert questionnaire_result["status"] == "QUESTIONNAIRE_RENDERING_PASS"
        assert questionnaire_result["rendered_question_periods"] == 1
        fenced_r = '```r\nx <- 1\nflag <- x < 2 & x > 0\nhtml <- "<div>text</div>"\n```'
        view = checker.author_review_text(
            '# Topic\n<style>.hidden_css { color: red; }</style>'
            '<script>hidden_script()</script><p>Definition &amp; limits</p>'
            '<p>References: <a href="https://example.org/source">Official source</a></p>'
            '\n## Materials\n' + fenced_r
        )
        assert 'hidden_css' not in view and 'hidden_script' not in view
        assert 'Definition & limits' in view and 'Official source (https://example.org/source)' in view
        assert fenced_r in view and view.index('Definition') < view.index('References') < view.index('Materials')

        # The phrase destination must ignore spacing on both sides, while
        # preserving the distinction between a question and its longer prefix.
        old_destination = source_record["questionnaire_evidence"][0]["skip_logic"][0]["destination"]
        source_record["questionnaire_evidence"][0]["skip_logic"][0]["destination"] = "跳至 FB001"
        checker.write_json(questionnaire_process / checker.SOURCE_RECORD_NAME, source_record)
        assert checker.validate_questionnaire_rendering(questionnaire_formal, questionnaire_process, questionnaire_note.name)["rendered_question_periods"] == 1
        source_record["questionnaire_evidence"][0]["skip_logic"][0]["destination"] = old_destination
        checker.write_json(questionnaire_process / checker.SOURCE_RECORD_NAME, source_record)
        original_note = questionnaire_note.read_text(encoding="utf-8")
        role_note = original_note.replace('data-summary-question-instruction="true"',
                                          'data-summary-question-detail-role="instruction"')
        questionnaire_note.write_text(role_note, encoding="utf-8")
        assert checker.validate_questionnaire_rendering(
            questionnaire_formal, questionnaire_process, questionnaire_note.name
        )["rendered_question_periods"] == 1
        source_record["questionnaire_evidence"][0]["skip_logic"][0]["when"] = "符合进入条件"
        checker.write_json(questionnaire_process / checker.SOURCE_RECORD_NAME, source_record)
        standalone_note = role_note.replace("→ 跳至 FB001", "符合进入条件 → 跳至 FB001")
        questionnaire_note.write_text(standalone_note, encoding="utf-8")
        assert checker.validate_questionnaire_rendering(
            questionnaire_formal, questionnaire_process, questionnaire_note.name
        )["rendered_question_periods"] == 1
        questionnaire_note.write_text(standalone_note.replace("FB001", "FB009"), encoding="utf-8")
        expect_failure(lambda: checker.validate_questionnaire_rendering(
            questionnaire_formal, questionnaire_process, questionnaire_note.name), "route differs")
        source_record["questionnaire_evidence"][0]["skip_logic"][0]["when"] = "1 是"
        checker.write_json(questionnaire_process / checker.SOURCE_RECORD_NAME, source_record)
        questionnaire_note.write_text(original_note, encoding="utf-8")

        # Both publication checks must accept the same multi-period headings.
        from check_definition_output import check_summary_prose
        first_period = questionnaire_note.read_text(encoding="utf-8")
        later_period = first_period.replace("2011", "2013")
        multi_note = (
            "## 摘要导读\n"
            "本主题分别记录两次调查中受访者是否工作，保留每个时期的结果，便于比较工作状态。\n"
            '<div class="raw-source-structure">' + first_period + later_period
            + '</div>\n## 定义\n'
        )
        multi_note = multi_note.replace(
            "本期询问上周工作情况。",
            "本期询问受访者上周是否工作，并按照回答继续询问工作信息。"
            "工作包括挣工资、做生意或为家庭经营帮工，是否接受后续提问取决于本题回答。",
        )
        questionnaire_note.write_text(multi_note, encoding="utf-8")
        source_record["questionnaire_evidence"][0]["periods"] = ["2011", "2013"]
        checker.write_json(questionnaire_process / checker.SOURCE_RECORD_NAME, source_record)
        results = []
        check_summary_prose(multi_note, results)
        assert all(item["ok"] for item in results), results
        stale_results = []
        check_summary_prose(multi_note.replace(
            "\n## 定义\n", '<div class="raw-source-link">旧目录导航</div>\n## 定义\n'
        ), stale_results)
        assert any(not item["ok"] for item in stale_results), stale_results
        assert checker.validate_questionnaire_rendering(
            questionnaire_formal, questionnaire_process, questionnaire_note.name
        )["rendered_question_periods"] == 2
        source_record["questionnaire_evidence"][0]["periods"] = ["2011"]
        checker.write_json(questionnaire_process / checker.SOURCE_RECORD_NAME, source_record)

        questionnaire_note.write_text(
            '<section class="raw-source-period" data-raw-source-period="2011" '
            'data-label="2011 年"><div data-summary-period-note="true">'
            '<div data-summary-period-note-title="true">问卷设计</div>'
            '本期询问工作情况。</div></section>',
            encoding="utf-8",
        )
        expect_failure(
            lambda: checker.validate_questionnaire_rendering(
                questionnaire_formal,
                questionnaire_process,
                questionnaire_note.name,
            ),
            "does not render question FA002",
        )

        questionnaire_note.write_text(
            '<section class="raw-source-period" data-raw-source-period="2011" '
            'data-label="2011 年">'
            '<div data-summary-period-note="true">'
            '<div data-summary-period-note-title="true">问卷设计</div>'
            '本期询问上周工作情况。</div>'
            '<div data-summary-period-note="true">'
            '<div data-summary-period-note-title="true">原题</div>'
            '上周您工作了至少一个小时吗？</div>'
            '<span data-summary-questionnaire-line="true">'
            '<strong data-summary-question-id="true">FA002</strong> '
            '上周您工作了至少一个小时吗？'
            '<span data-summary-question-option="true">1 是</span>'
            '<span data-summary-question-instruction="true">→ 跳至 FB001</span>'
            '<span data-summary-question-option="true">2 否</span>'
            '</span></section>',
            encoding="utf-8",
        )
        expect_failure(
            lambda: checker.validate_questionnaire_rendering(
                questionnaire_formal,
                questionnaire_process,
                questionnaire_note.name,
            ),
            "must contain exactly one questionnaire design note",
        )

        questionnaire_note.write_text(
            '<section class="raw-source-period" data-raw-source-period="2011" '
            'data-label="2011 年"></section>',
            encoding="utf-8",
        )
        source_record["questionnaire_evidence"][0]["rendered_in_copy"] = False
        checker.write_json(
            questionnaire_process / checker.SOURCE_RECORD_NAME,
            source_record,
        )
        expect_failure(
            lambda: checker.validate_questionnaire_rendering(
                questionnaire_formal,
                questionnaire_process,
                questionnaire_note.name,
            ),
            "is not marked as rendered",
        )

        complete_impact(checker, formal, process)
        # Current records use content/structure checks, not a minimum prose length.
        impact_path = process / checker.IMPACT_NAME
        original_impact = json.loads(impact_path.read_text(encoding="utf-8"))
        short_impact = json.loads(json.dumps(original_impact))
        short_impact.update(schema_version=checker.IMPACT_SCHEMA_VERSION,
                            status=checker.IMPACT_SCOPE_STATUS, change_summary="修正字典。")
        short_impact["question_groups"][0].update(name="支持", respondent="本人",
            official_source="问卷p48", definition_use="支持判定", draft_location="摘要")
        checker.write_json(impact_path, short_impact)
        checker.validate_impact(formal, process, "025")
        short_impact["change_summary"] = ""
        checker.write_json(impact_path, short_impact)
        expect_failure(lambda: checker.validate_impact(formal, process, "025"), "change_summary")
        checker.write_json(impact_path, original_impact)
        initialize_fixture_audit(checker, formal, process, "025", files)
        # Current delivery needs only the two analysis workbooks; inherited
        # full workbooks remain mandatory when the result record declares them.
        result_path = process / checker.RESULT_CHECK_NAME
        original_result = result_path.read_bytes()
        bound = {role: {"path": name, "sha256": checker.sha256_file(formal / name)}
                 for role, name in files.items()}
        assert checker.validate_result_check(formal, process, bound)["scope"] == "complete"
        result_record = json.loads(original_result.decode("utf-8"))
        legacy_tables = [formal / "db_old.xlsx", formal / "codebook_old.xlsx"]
        for table in legacy_tables:
            table.write_text("retained historical table", encoding="utf-8")
            result_record["artifacts"][table.name] = checker.sha256_file(table)
        checker.write_json(result_path, result_record)
        assert checker.validate_result_check(formal, process, bound)["scope"] == "complete"
        legacy_tables[0].unlink()
        expect_failure(lambda: checker.validate_result_check(formal, process, bound), "已变化")
        legacy_tables[1].unlink()
        result_path.write_bytes(original_result)
        audit_path = process / checker.AUDIT_NAME
        complete_audit(checker, audit_path)
        # A new execution-first topic can publish without an extra reader role.
        ready = checker.validate_audit(formal, process, "025")
        assert ready["reader_review"] == {"status": "NOT_REQUESTED", "required": False}
        assert ready["supplementary_review"] is None
        # An older publication report without the field is equivalent to None.
        readiness_path = process / checker.REPORT_NAME
        old_readiness = json.loads(readiness_path.read_text(encoding="utf-8"))
        old_readiness.pop("supplementary_review")
        checker.write_json(readiness_path, old_readiness)
        assert checker.verify_existing_readiness(formal, process, "025")["supplementary_review"] is None

        from execution_report import input_hashes
        note = formal / files["note"]
        review_input = process / "supplementary_input.txt"
        review_output = process / "supplementary_output.txt"
        review_input.write_text("current evidence", encoding="utf-8")
        review_output.write_text("independent reviewer conclusion", encoding="utf-8")
        role = "成品补充审核"
        review = {
            "status": "pass", "mode": "independent", "agent_id": "reviewer",
            "evidence": "checked current artifacts", "inputs": input_hashes([note, review_input]),
            "review_output": {"path": str(review_output), "sha256": checker.sha256_file(review_output).lower()},
            "findings": [],
        }
        execution_path = process / "execution_report.json"
        execution = {"primary_agent_id": "author", "stage_reviews": {role: review}}
        checker.write_json(execution_path, execution)
        supplementary = checker.validate_audit(formal, process, "025")
        assert supplementary["supplementary_review"]["record"]["agent_id"] == "reviewer"
        checker.verify_existing_readiness(formal, process, "025")
        # A new or changed review must also invalidate the earlier readiness report.
        review["evidence"] = "updated conclusion"
        checker.write_json(execution_path, execution)
        expect_failure(lambda: checker.verify_existing_readiness(formal, process, "025"), "supplementary_review")
        review["evidence"] = "checked current artifacts"
        for status in ("pending", "blocked"):
            review["status"] = status
            checker.write_json(execution_path, execution)
            expect_failure(lambda: checker.validate_audit(formal, process, "025"), role)
        review["status"] = "pass"
        review["findings"] = [{"resolved": False}]
        checker.write_json(execution_path, execution)
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), "Unresolved")
        review["findings"] = []
        for mode, agent_id, output in (("isolated", "reviewer", review["review_output"]),
                                       ("independent", "author", review["review_output"]),
                                       ("independent", "reviewer", None)):
            review.update(mode=mode, agent_id=agent_id, review_output=output)
            checker.write_json(execution_path, execution)
            expect_failure(lambda: checker.validate_audit(formal, process, "025"), "独立代理")
        review.update(mode="independent", agent_id="reviewer", review_output={
            "path": str(review_output), "sha256": checker.sha256_file(review_output).lower()})
        review["inputs"] = input_hashes([review_input])
        checker.write_json(execution_path, execution)
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), "未绑定")
        review["inputs"] = input_hashes([note, review_input])
        checker.write_json(execution_path, execution)
        original_note = note.read_bytes()
        note.write_bytes(original_note + b"\nchanged")
        expect_failure(lambda: checker.publication_supplementary_review(process, note), "输入已变化")
        note.write_bytes(original_note)
        review_output.write_text("changed conclusion", encoding="utf-8")
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), "交付的结论缺失或已变化")
        review_output.write_text("independent reviewer conclusion", encoding="utf-8")
        review_input.write_text("changed evidence", encoding="utf-8")
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), "输入已变化")
        review_input.write_text("current evidence", encoding="utf-8")
        copy_path = formal / "文案.md"
        copy_existed = copy_path.exists()
        copy_before = copy_path.read_bytes() if copy_existed else b""
        if not copy_existed:
            copy_path.write_text("synthetic approved reader copy", encoding="utf-8")
        content_role = "文案内容审核"
        content_review = {
            **review, "inputs": input_hashes([copy_path]),
            "evidence": "Synthetic pre-generation content review",
        }
        execution["stage_reviews"][content_role] = content_review
        checker.write_json(execution_path, execution)
        assert checker.validate_audit(formal, process, "025")["copy_content_review"]["role"] == content_role
        checker.verify_existing_readiness(formal, process, "025")
        content_review["evidence"] = "Updated content review conclusion"
        checker.write_json(execution_path, execution)
        expect_failure(lambda: checker.verify_existing_readiness(formal, process, "025"), "copy_content_review")
        content_review["status"] = "blocked"
        checker.write_json(execution_path, execution)
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), content_role)
        content_review["status"] = "pass"
        checker.write_json(execution_path, execution)
        approved_copy = copy_path.read_bytes()
        copy_path.write_bytes(approved_copy + b"\nchanged")
        expect_failure(lambda: checker.publication_copy_review(process, formal), "输入已变化")
        if copy_existed:
            copy_path.write_bytes(copy_before)
        else:
            copy_path.unlink()
        execution_path.unlink()
        checker.validate_audit(formal, process, "025")
        assert "review_scope" in ready and "full_read_confirmation" not in ready
        assert "audited_at" not in ready and checker.validate_iso_datetime(ready["checked_at"])
        current_audit = json.loads(audit_path.read_text(encoding="utf-8"))
        before = audit_path.read_bytes()
        checker.validate_audit(formal, process, "025", write_report=False)
        assert audit_path.read_bytes() == before
        missing_scope = dict(current_audit, review_scope="")
        checker.write_json(audit_path, missing_scope)
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), "review_scope")
        checker.write_json(audit_path, dict(current_audit, audited_at="2099-01-01T00:00:00+00:00"))
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), "checked_at")
        legacy = dict(current_audit, schema_version=5,
                      audited_at="2026-08-12T03:30:00+08:00",
                      full_read_confirmation="历史记录声明已按最终拼装顺序完整通读全文及公开 R。")
        legacy.pop("review_scope")
        checker.write_json(audit_path, legacy)
        legacy_bytes = audit_path.read_bytes()
        legacy_ready = checker.validate_audit(formal, process, "025", write_report=False)
        assert legacy_ready["audited_at"] == legacy["audited_at"]
        assert audit_path.read_bytes() == legacy_bytes
        checker.write_json(audit_path, current_audit)
        reader_init = checker.initialize_reader_review(
            formal, process, "025", files["note"]
        )
        draft = json.loads((process / checker.READER_REVIEW_NAME).read_text(encoding="utf-8"))
        expect_failure(lambda: checker.validate_audit(formal, process, "025"),
                       "reader review status must be")
        initialize_fixture_audit(checker, formal, process, "025", files, overwrite=True)
        complete_audit(checker, audit_path)
        expect_failure(lambda: checker.validate_audit(formal, process, "025"),
                       "ordinary-reader review is required")
        checker.initialize_reader_review(formal, process, "025", files["note"])
        reader_input_path = process / checker.READER_INPUT_NAME
        reader_input = reader_input_path.read_text(encoding="utf-8")
        assert reader_init["allowed_inputs"] == [str(reader_input_path)]
        assert reader_init["review_input"] == str(reader_input_path)
        assert str(reader_input_path) in reader_init["reviewer_prompt"]
        assert "正式目录" in reader_init["reviewer_prompt"]
        source_blocks = checker.reader_review_block_sources((formal / files["note"]).read_text(encoding="utf-8-sig"))
        assert draft["status"] == "DRAFT"
        for block, source in zip(draft["blocks"], source_blocks, strict=True):
            assert block["source_text"] == checker.normalized_visible_text(source["review_text"])
            assert block["original_excerpt"] in block["source_text"]
            assert block["result"] == "pending" and not block["plain_paraphrase"]
        scoped_input = checker.build_reader_input(
            "025",
            "## 摘要导读\n读者内容。\n\n## 定义\n定义内容。\n\n"
            "## 材料\n### 2-代码材料\ninstall_github('private-review-input')\n",
        )
        assert "读者内容" in scoped_input
        assert "\n## 摘要导读\n" not in scoped_input
        assert "install_github" not in scoped_input
        assert "## 材料" not in scoped_input
        assert "不再复制整篇笔记" in scoped_input
        long_note = (
            "## 摘要导读\n简明摘要。\n\n"
            "## 定义\n" + ("很长的定义内容。" * 5000) + "\n\n## 材料\n内部材料。\n"
        )
        long_blocks = checker.reader_review_block_sources(long_note)
        full_flow = next(
            item["review_text"]
            for item in long_blocks
            if item["name"] == "full_note_flow"
        )
        assert len(full_flow) < 500
        assert "很长的定义内容。很长的定义内容。" not in full_flow
        assert all(len(line) < 200 for line in full_flow.splitlines())
        assert len(checker.build_reader_input("025", long_note)) < len(long_note) / 2
        expect_failure(lambda: checker.validate_audit(formal, process, "025"), "status")
        complete_reader_review(checker, formal, process)
        result = checker.validate_audit(formal, process, "025")
        assert result["status"] == "PUBLISH_READY"
        assert result["scope_count"] == len(checker.REQUIRED_SCOPES)
        assert result["finding_count"] == 1
        verified = checker.verify_existing_readiness(formal, process, "025")
        assert verified["status"] == "PUBLISH_READY_VERIFIED"
        upload = verified["upload"]
        expected_body = (formal / files["note"]).read_text(encoding="utf-8-sig")
        assert upload["note"] == str((formal / files["note"]).resolve())
        assert upload["body_check"]["length_utf16"] == len(expected_body) + 1
        assert upload["body_check"]["head"] == expected_body[:160]
        assert upload["body_check"]["tail"] == expected_body[-150:]
        assert "\r" not in upload["body_check"]["head"]
        assert [item["role"] for item in upload["attachments"]] == ["analysis_db", "analysis_codebook"]
        assert all(Path(item["path"]).is_absolute() for item in upload["attachments"])
        codebook_only = checker.verify_existing_readiness(formal, process, "025", without_data_attachment=True)
        assert [item["role"] for item in codebook_only["upload"]["attachments"]] == ["analysis_codebook"]
        assert codebook_only["upload"]["omitted_attachment_roles"] == ["analysis_db"]
        assert codebook_only["artifacts"]["analysis_db"] == verified["artifacts"]["analysis_db"]
        omission_cli = subprocess.run(
            [sys.executable, str(CHECKER_PATH), "verify-ready", "--formal-dir", str(formal),
             "--process-dir", str(process), "--topic-id", "025", "--without-data-attachment"],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        assert omission_cli.returncode == 0, omission_cli.stderr
        assert [item["role"] for item in json.loads(omission_cli.stdout)["upload"]["attachments"]] == ["analysis_codebook"]
        assert not (process / "execution_report.json").exists()

        missing_browser_target = subprocess.run(
            [sys.executable, str(CHECKER_PATH), "verify-ready",
             "--formal-dir", str(formal), "--process-dir", str(process),
             "--topic-id", "025", "--start-sync",
             "--database", "CHARLS", "--topic-name", "家庭支持"],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        assert missing_browser_target.returncode != 0
        assert "--post-id and --base-url" in missing_browser_target.stderr
        assert not (process / "execution_report.json").exists()

        unchanged = {name: (formal / name).read_bytes() for name in files.values()}
        readiness_bytes = (process / checker.REPORT_NAME).read_bytes()
        prepared_run = prepare_sync_command(formal, process)
        assert prepared_run.stdout.isascii()
        prepared = json.loads(prepared_run.stdout)
        prepared_action = prepared["browser_action"]
        assert prepared_action["browser_binding"] == "dbCodeBookBrowser"
        assert "preload_script" in prepared_action
        assert "run_script" not in prepared_action
        preparation = json.loads((process / "execution_report.json").read_text(encoding="utf-8"))
        assert preparation["stages"][0]["stage_id"] == "website_preparation"
        assert preparation["stages"][0]["status"] == "running"

        started = json.loads(sync_command(formal, process).stdout)
        assert "upload" not in started
        browser_action = started["browser_action"]
        assert browser_action["payload"]["sync_run_id"] == started["execution"]["run_id"]
        assert browser_action["payload"]["sync_attempt"] == started["execution"]["attempt"]
        assert "preload_script" not in browser_action
        assert "run_script" in browser_action
        assert browser_action["preload_sha256"] == prepared_action["preload_sha256"]
        assert browser_action["existing_tab_match"] == [
            "http://localhost:8000/nodes/post/221/",
            "http://localhost:8000/nodes/edit/221/",
        ]
        assert browser_action["payload"]["expected_title_parts"] == [
            "charls", "家庭支持"
        ]
        assert browser_action["payload"]["identity_title_parts"] == ["charls", "家庭支持"]
        assert browser_action["payload"]["desired_title"] == (
            "CHARLS — 家庭支持（Family Support）"
        )
        assert browser_action["payload"]["note"] == upload["note"]
        assert browser_action["payload"]["body_check"] == upload["body_check"]
        assert browser_action["payload"]["dispatch_limit_ms"] == 60000
        assert [item["name"] for item in browser_action["payload"]["attachments"]] == [
            "analysis_db.xlsx", "analysis_codebook.xlsx"
        ]
        preload_script = prepared_action["preload_script"]
        assert 'chooser.setFiles([filePath])' in preload_script
        assert 'const titleDeadline = Date.now() + 5000' in preload_script
        assert 'titleValue.toLocaleLowerCase().includes(String(part).toLocaleLowerCase())' in preload_script
        assert 'await title.fill(payload.desired_title)' in preload_script
        assert 'button[title="删除"]' in preload_script
        assert 'body.length !== payload.body_check.length_utf16' in preload_script
        assert 'JSON.stringify(actualNames) !== JSON.stringify(expectedNames)' in preload_script
        assert 'timings.open_edit_ms' in preload_script
        assert 'timings.identity_check_ms' in preload_script
        assert 'timings.title_update_ms' in preload_script
        assert 'timings.body_import_ms' in preload_script
        assert 'timings.attachments_ms' in preload_script
        assert 'timings.submit_and_return_ms' in preload_script
        assert 'dispatchLatencyMs > payload.dispatch_limit_ms' in preload_script
        assert 'dispatch_latency_ms: dispatchLatencyMs' in preload_script
        assert 'sync_elapsed_to_browser_return_ms' in preload_script
        assert 'quality_checks' in preload_script
        run_script = browser_action["run_script"]
        assert "await resolveDbCodeBookTab" in run_script
        assert "syncDbCodeBookPost(dbCodeBookSyncTab, dbCodeBookSyncPayload)" in run_script
        assert "syncDbCodeBookPost(tab, dbCodeBookSyncPayload)" not in run_script
        assert len(run_script) < len(preload_script) // 2
        assert browser_action["payload"]["sync_started_at"] == started["execution"]["started_at"]
        assert "setInputFiles" not in preload_script
        created = checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "CHARLS", "025", "家庭支持",
            "025 CHARLS 家庭支持", create=True, directory_tag="medical",
        )
        assert created["payload"]["post_id"] == ""
        assert created["payload"]["post_url"] is None
        assert created["existing_tab_match"] == ["http://localhost:8000/nodes/edit/"]
        assert created["payload"]["directory_tag"] == "medical"
        assert created["payload"]["desired_title"] == "CHARLS 家庭支持"
        assert created["payload"]["database_category"] == "CHARLS"
        historical = checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "NHANESIII", "001", "人口学",
            "NHANES III — 人口学（Demographics）", create=True, directory_tag="常用模块",
        )
        assert historical["payload"]["database_category"] == "NHANES III"
        assert historical["payload"]["expected_title_parts"] == ["NHANES III", "人口学"]
        for dataset_id, category in (("nhis_pre1997", "NHIS 1996年及以前"), ("nhis_1997_2018", "NHIS 1997—2018"), ("nhis_2019_plus", "NHIS 2019年及以后")):
            nhis_action = checker.build_cua_sync_action(
                upload, "http://localhost:8000", "", "NHIS", "001", "人口学",
                "NHIS — 人口学（Demographics）", create=True, directory_tag="常用模块", dataset_id=dataset_id,
            )
            assert nhis_action["payload"]["database_category"] == category
            assert nhis_action["payload"]["expected_title_parts"] == ["NHIS", "人口学"]
        expect_failure(lambda: checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "NHIS", "001", "人口学",
            "NHIS — 人口学（Demographics）", create=True, directory_tag="常用模块",
        ), "explicit supported dataset_id")
        for language, category in (("ko", "KLoSA（韩文）"), ("en", "KLoSA（英文）")):
            korean_action = checker.build_cua_sync_action(
                upload, "http://localhost:8000", "", "klosa", "004", "吸烟",
                "KLoSA — 吸烟（Smoking）", create=True, directory_tag="健康行为", language=language,
            )
            assert korean_action["payload"]["database_category"] == category
            assert korean_action["payload"]["expected_title_parts"] == ["klosa", "吸烟"]
        expect_failure(lambda: checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "klosa", "004", "吸烟",
            "KLoSA — 吸烟（Smoking）", create=True, directory_tag="健康行为",
        ), "verified source language")
        unnumbered = checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "ELSA", "003", "生活质量 CASP-19",
            "ELSA 生活质量 CASP-19", create=True, directory_tag="medical",
        )
        assert unnumbered["payload"]["desired_title"] == "ELSA 生活质量 CASP-19"
        isolated = checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "CHARLS", "isolated_ADL", "日常生活活动能力",
            "CHARLS — 日常生活活动能力（ADL）", create=True, directory_tag="健康",
        )
        assert isolated["payload"]["desired_title"] == "CHARLS — 日常生活活动能力（ADL）"
        local_action = checker.build_cua_sync_action(
            upload, "http://localhost:8000", "local-384", "ELSA", "004", "孤独感",
        )
        assert local_action["payload"]["edit_url"] == "http://localhost:8000/nodes/edit/384/"
        assert local_action["payload"]["desired_title"] == "ELSA 孤独感"
        assert local_action["payload"]["identity_title_parts"] == ["ELSA", "孤独感"]
        assert local_action["payload"]["taxonomy_plan"] == {}
        with tempfile.TemporaryDirectory() as nav_folder:
            nav_before = Path(nav_folder)/'before.md'
            nav_after = Path(nav_folder)/'after.md'
            nav_before.write_text('正文<div class="raw-source-link">dbCodeBook 目录</div>尾部', encoding='utf-8')
            nav_after.write_text('正文尾部', encoding='utf-8')
            nav_upload = dict(upload, note=str(nav_after), attachments=[], navigation_removal={
                'before':str(nav_before), 'before_sha256':checker.sha256_file(nav_before), 'attachment_names':['data.xlsx']})
            nav_action = checker.build_cua_sync_action(nav_upload, 'http://localhost:8000', 'local-384', 'ELSA', '004', '孤独感')
            assert nav_action['payload']['attachments'] == []
            assert nav_action['payload']['navigation_removal']['attachment_names'] == ['data.xlsx']
            nav_after.write_text('其他正文尾部', encoding='utf-8')
            expect_failure(lambda: checker.build_cua_sync_action(nav_upload, 'http://localhost:8000', 'local-384', 'ELSA', '004', '孤独感'), '之外的正文')
        mapped_action = checker.build_cua_sync_action(
            upload, "http://localhost:8000", "134", "CHARLS", "009", "IADL", edit_id="337",
        )
        assert mapped_action["payload"]["edit_url"] == "http://localhost:8000/nodes/edit/337/"
        assert mapped_action["payload"]["post_url"] == "http://localhost:8000/nodes/post/134/"
        assert mapped_action["payload"]["post_id"] == "134"
        for invalid_edit_id in ("0", "01", "local-337", "../337", "337?x=1", ""):
            expect_failure(lambda: checker.build_cua_sync_action(
                upload, "http://localhost:8000", "134", "CHARLS", "009", "IADL", edit_id=invalid_edit_id,
            ), "positive integer")
        expect_failure(lambda: checker.build_cua_sync_action(
            upload, "http://localhost:8000", "", "CHARLS", "009", "IADL", create=True, edit_id="337",
        ), "--create cannot be combined with --edit-id")
        taxonomy_action = checker.build_cua_sync_action(
            upload, "http://localhost:8000", "local-384", "ELSA", "004", "孤独感",
            taxonomy_plan={"directory_tag": {"value": "心理社会", "mode": "existing"},
                           "cross_database_topic": {"value": "孤独感", "mode": "create",
                                                    "options": ["生活质量"], "reason": "不同测量概念"}},
        )
        assert taxonomy_action["payload"]["taxonomy_plan"]["cross_database_topic"]["mode"] == "create"
        assert 'taxonomy = await applyWebsiteTaxonomy' in taxonomy_action["preload_script"]
        assert 'timings, keep, taxonomy,' in taxonomy_action["preload_script"]
        assert 'await verifyWebsiteTaxonomy(tab, taxonomy)' in taxonomy_action["preload_script"]
        expect_failure(lambda: checker.build_cua_sync_action(
            upload, "http://localhost:8000", "local-384", "ELSA", "004", "孤独感",
            taxonomy_plan={"cross_database_topic": {"value": "孤独感", "mode": "create"}},
        ), "reviewed options and reason")
        for invalid_id in ("local-0", "local-01", "local--1", "LOCAL-384", "local-384/", "../384", "384?x=1"):
            expect_failure(lambda: checker.build_cua_sync_action(
                upload, "http://localhost:8000", invalid_id, "ELSA", "004", "孤独感"
            ), "positive integer")
        assert created["preload_sha256"] == prepared_action["preload_sha256"]
        assert 'if (blank.title || blank.body || blank.attachments)' in preload_script
        assert 'name: /发布文章/' in preload_script
        assert 'waitForLoadState({ state: "domcontentloaded" })' not in preload_script
        assert 'post_url: postUrl' in preload_script
        node = shutil.which("node")
        if node:
            preflight_fixture = root / "website_preflight.mjs"
            preflight_fixture.write_text(
                '''import assert from "node:assert/strict";
const tab = { url: async () => "http://localhost:8000/nodes/post/221/" };
let selectedUrl = "http://localhost:8000/nodes/post/221/";
let listedTabs = [{ id: "tab-1", url: selectedUrl }, { id: "blank" }];
const agent = { browsers: {
  list: async () => { throw new Error("must not rediscover browsers"); },
  get: async () => { throw new Error("must not switch browsers"); }
} };
let dbCodeBookBrowser = { browserId: "chrome-existing", tabs: {
  selected: async () => selectedUrl === null ? undefined : ({ url: async () => selectedUrl }),
  list: async () => listedTabs,
  get: async tabId => { assert.equal(tabId, "tab-1"); return tab; }
} };
let result;
const nodeRepl = { write: value => { result = JSON.parse(value); } };
''' + preload_script + '''
assert.equal(result.status, "SYNC_TAB_READY");
const prefix = "http://localhost:8000/nodes/post/";
assert.equal(validDbCodeBookPostUrl(prefix + "local-384/", {create:false, post_url_prefix:prefix, post_url:prefix + "384/"}), true);
for (const id of ["384", "local-384"]) {
  assert.equal(validDbCodeBookPostUrl(prefix + id + "/", {create:true, post_url_prefix:prefix}), true);
  assert.equal(validDbCodeBookPostUrl(prefix + id + "/", {create:false, post_url_prefix:prefix, post_url:prefix + id + "/"}), true);
}
for (const url of [prefix + "0/", prefix + "local-0/", prefix + "local-01/", prefix + "local-384/?x=1", prefix + "local-384/#x", prefix + "local-384/extra/", "http://evil.test/nodes/post/local-384/"]) {
  assert.equal(validDbCodeBookPostUrl(url, {create:true, post_url_prefix:prefix}), false);
}
assert.equal(validDbCodeBookPostUrl(prefix + "local-385/", {create:false, post_url_prefix:prefix, post_url:prefix + "local-384/"}), false);
assert.equal(result.url, "http://localhost:8000/nodes/post/221/");
dbCodeBookBrowser = { ...dbCodeBookBrowser, browserId: "edge-existing" };
selectedUrl = null;
assert.equal(await resolveDbCodeBookTab(["http://localhost:8000/nodes/post/221/"]), tab);
const savedBrowser = dbCodeBookBrowser;
dbCodeBookBrowser = undefined;
await assert.rejects(resolveDbCodeBookTab(["http://localhost:8000/nodes/post/221/"]), /dbCodeBookBrowser/);
dbCodeBookBrowser = savedBrowser;
selectedUrl = "http://localhost:8000/home/charls/";
listedTabs = [...listedTabs, { id: "tab-2", url: "http://localhost:8000/nodes/edit/221/" }];
await assert.rejects(
  resolveDbCodeBookTab([
    "http://localhost:8000/nodes/post/221/",
    "http://localhost:8000/nodes/edit/221/"
  ]),
  /当前找到 2 个/
);
console.log("website preflight self-binding PASS");
''',
                encoding="utf-8",
            )
            preflight_run = subprocess.run(
                [node, str(preflight_fixture)], capture_output=True, text=True, encoding="utf-8"
            )
            assert preflight_run.returncode == 0, preflight_run.stderr
            assert "website preflight self-binding PASS" in preflight_run.stdout
            submit_code = 'const saveUrl =' + preload_script.split(
                'const saveUrl =', 1
            )[1].split('timings.submit_and_return_ms =', 1)[0]
            submit_test = r'''
const assert = require("node:assert/strict");
async function run(create, outcome) {
  const state = { clicks: 0, loaded: false, url: "/nodes/edit/221/" };
  const payload = {create, edit_url:"http://localhost:8000/nodes/edit/377/", success_url_pattern: "**/nodes/post/*/"};
  const startedAt = Date.now(), dbCodeBookOperationReceipt = {};
  let submissionStarted = false, complete, fail, waitOptions, respond, noResponse;
  const validDbCodeBookPostUrl = url => url === "/nodes/post/221/";
  const tab = {url: async () => state.url, playwright: {
    waitForEvent: (name, options) => {
      assert.equal(name, 'request');
      const request = {method:()=>create?'POST':'PUT', url:()=>create?
        'http://localhost:8000/nodes/api/posts/':'http://localhost:8000/nodes/api/posts/377/update/'};
      assert.equal(options.predicate(request), true);
      return Promise.resolve(request);
    },
    waitForResponse: (predicate, options) => {
      assert.equal(options.timeoutMs, 30000);
      const request = {method:()=>create?'POST':'PUT', url:()=>create?
        'http://localhost:8000/nodes/api/posts/':'http://localhost:8000/nodes/api/posts/377/update/'};
      assert.equal(predicate({request:()=>request}), true);
      for (const wrong of [{...request,method:()=> 'GET'}, {...request,url:()=> 'http://localhost:8000/nodes/api/posts/179/update/'},
        {...request,url:()=> 'http://evil.test/nodes/api/posts/377/update/'}])
        assert.equal(predicate({request:()=>wrong}), false);
      return new Promise((resolve,reject)=>{respond=resolve; noResponse=reject;});
    },
    waitForURL: (pattern, options) => {
      waitOptions = options;
      return new Promise((resolve, reject) => {complete = resolve; fail = reject;});
    },
    getByRole: (role, {name}) => ({click: async options => {
      assert.equal(role, "button");
      assert.equal(String(name), create ? "/发布文章/" : "更新文章");
      assert.equal(options.noWaitAfter, true);
      state.clicks++;
      if (outcome === 'no-response') {noResponse(new Error('response timeout')); return;}
      respond({status:()=>outcome==='rejected'?400:200, ok:()=>outcome!=='rejected',
        json:async()=>{if(outcome==='unreadable') throw new Error('response body unavailable');
          return {status:['rejected','app-error'].includes(outcome)?'error':'success', message:'database is locked'};}});
      if (['rejected','app-error'].includes(outcome)) return;
      if (['timeout','late-return'].includes(outcome)) {
        if (outcome==='late-return') state.url='/nodes/post/221/';
        fail(new Error("navigation timeout")); return;
      }
      state.url = outcome === "wrong" ? "/nodes/post/999/" : "/nodes/post/221/";
      // The destination commits, but its load event never fires.
      if (waitOptions.waitUntil === "commit") complete();
    }})
  }};
  try {
    const result = await Promise.race([(async () => {SUBMIT_CODE})(),
      new Promise((_, reject) => setTimeout(() => reject(new Error("still waiting for load")), 50))]);
    assert.equal(state.loaded, false);
    if (['rejected','app-error'].includes(outcome)) {
      assert.equal(result.status,'SYNC_SAVE_REJECTED');
      assert.equal(result.error,'database is locked');
      assert.equal(result.save_response.http_status,outcome==='rejected'?400:200);
      assert.equal(result.content_rollback_status,'NOT_VERIFIED');
    }
    if (outcome==='no-response') assert.equal(result.status,'SUBMISSION_UNCERTAIN');
    if (outcome==='late-return') assert.equal(result,undefined,'A verified current article URL completes normally');
    if (['wrong','timeout'].includes(outcome)) {
      assert.equal(result.ok,false);
      assert.equal(result.status,'SUBMISSION_UNCERTAIN');
      assert.equal(result.save_response.http_status,200);
      assert.equal(result.save_response.status,'success');
      assert.equal(result.next_action,'sync-observe');
      assert.match(result.error,outcome==='timeout'?/navigation timeout/:/未返回文章地址/);
    }
    if (outcome==='unreadable') assert.match(dbCodeBookOperationReceipt.save_response.body_error,/unavailable/);
  } finally {
    assert.equal(state.clicks, 1);
    assert.equal(submissionStarted, true);
  }
}
(async () => {
  await run(false, "saved");
  await run(true, "saved");
  for (const outcome of ['rejected','app-error','no-response','unreadable']) await run(false,outcome);
  await run(false, "wrong");
  await run(false, "timeout");
  await run(false, "late-return");
})().catch(error => {console.error(error); process.exitCode = 1;});
'''.replace("SUBMIT_CODE", submit_code)
            subprocess.run([node, "-e", submit_test], check=True)
            category_code = preload_script.split("const categoryOptions =", 1)[1].split(
                'const metadata =', 1
            )[0]
            category_test = r'''
const assert = require("node:assert/strict");
async function selectDatabase(database, options, visible = true, alreadyOpen = false) {
  const payload = { database, database_category: database };
  let selected, buttonClicks = 0, menuClicks = 0, groupOpened = null;
  const tab = { playwright: {
    evaluate: async () => options,
    locator: () => ({
      isVisible: async () => visible,
      selectOption: async option => { assert.equal(visible, true); selected = option.value; }
    }),
    getByRole: (role, option) => {
      assert.equal(option.exact, true);
      if (role === "button") {
        assert.equal(option.name, "数据库");
        return {getAttribute: async name => {
          assert.equal(name, "aria-expanded"); return alreadyOpen ? "true" : "false";
        }, click: async () => {buttonClicks++;}};
      }
      assert.equal(role, "menuitem");
      return {click: async () => {
        if (options.some(item => item.group === option.name)) {
          groupOpened = option.name; menuClicks++; return;
        }
        const match = options.filter(item => item.label === option.name);
        if (match[0]?.group) assert.equal(groupOpened, match[0].group);
        assert.equal(match.length, 1); selected = match[0].value; menuClicks++;
      }};
    }
  } };
  CATEGORY_CODE
  assert.equal(menuClicks, visible ? 0 : options.some(item => item.group) ? 2 : 1);
  assert.equal(buttonClicks, visible || alreadyOpen ? 0 : 1);
  return selected;
}
(async () => {
  const options = [{label: "CHARLS", value: "1"}, {label: "KLoSA", value: "2"}];
  assert.equal(await selectDatabase("CHARLS", options), "1");
  assert.equal(await selectDatabase(" charls ", options), "1");
  assert.equal(await selectDatabase("klosa", options), "2");
  const languageOptions = [{label: "KLoSA（韩文）", value: "ko"}, {label: "KLoSA（英文）", value: "en"}];
  assert.equal(await selectDatabase("KLoSA（韩文）", languageOptions), "ko");
  assert.equal(await selectDatabase("KLoSA（英文）", languageOptions), "en");
  const menuOptions = [{label:"HRS", value:"HRS"}, {label:"RAND HRS", value:"RAND HRS"}];
  assert.equal(await selectDatabase("hrs", menuOptions, false), "HRS");
  assert.equal(await selectDatabase("HRS", menuOptions, false, true), "HRS");
  assert.equal(await selectDatabase("NHIS 2019年及以后", [{label:"NHIS 2019年及以后",value:"nhis-modern",group:"NHIS"}], false), "nhis-modern");
  await assert.rejects(selectDatabase("HRS", [...menuOptions, menuOptions[0]], false));
  await assert.rejects(selectDatabase("MHAS", menuOptions, false));
  await assert.rejects(selectDatabase("KLoSA", languageOptions));
  await assert.rejects(selectDatabase("ELSA", options));
  await assert.rejects(selectDatabase("charls", [...options, options[0]]));
})().catch(error => { console.error(error); process.exitCode = 1; });
'''.replace("CATEGORY_CODE", "const categoryOptions =" + category_code)
            subprocess.run([node, "-e", category_test], check=True)
            attachment_code = 'const sidebar = ' + preload_script.split('const sidebar = ', 1)[1].split('timings.attachments_ms =', 1)[0]
            attachment_code = attachment_code.replace('    }\n    const sidebar = tab.playwright.locator("#documents-sidebar-list");', '')
            attachment_code = 'let keep; const phase = null;\n' + attachment_code
            attachment_test = r'''
const assert = require("node:assert/strict");
async function run(initial, previousResult, changes = {}) {
  let names = [...initial];
  const actions = [];
  const payload = {create: false, post_url: "post/221", previous_sync: previousResult,
    attachments: [{name: "db.xlsx", path: "db.xlsx", sha256: "db-new"},
                  {name: "book.xlsx", path: "book.xlsx", sha256: "book-new"}], ...changes};
  const sidebar = { innerText: async () => names.join("\n"), locator: () => ({
    count: async () => names.length,
    last: () => ({click: async () => {actions.push("delete:" + names.pop());}})
  })};
  const tab = {playwright: {locator: () => sidebar}};
  async function chooseVisibleFile(tab, selector, path) {actions.push("upload:" + path); names.push(path);}
  ATTACHMENT_CODE
  return {actions, names, keep};
}
(async () => {
  const signatures = [{name: "db.xlsx", sha256: "db-new"}, {name: "book.xlsx", sha256: "book-new"}];
  const previous = {post_url: "post/221", attachment_signatures: signatures};
  assert.deepEqual((await run(["db.xlsx", "book.xlsx"], previous)).actions, []);
  const secondChanged = {post_url: "post/221", attachment_signatures: [signatures[0], {...signatures[1], sha256:"old"}]};
  assert.deepEqual((await run(["db.xlsx", "book.xlsx"], secondChanged)).actions, ["delete:book.xlsx", "upload:book.xlsx"]);
  const firstChanged = {post_url: "post/221", attachment_signatures: [{...signatures[0], sha256:"old"}, signatures[1]]};
  const replaced = await run(["db.xlsx", "book.xlsx"], firstChanged);
  assert.deepEqual(replaced.names, ["db.xlsx", "book.xlsx"]);
  assert.equal(replaced.actions.length, 4);
  assert.equal((await run(["db.xlsx", "book.xlsx"], {...previous,post_url:"post/other"})).keep, 0);
  assert.equal((await run(["book.xlsx", "db.xlsx"], previous)).keep, 0);
  console.log("ATTACHMENT_REUSE_PASS");
})().catch(error => {console.error(error);process.exitCode=1;});
'''.replace("ATTACHMENT_CODE", attachment_code.replace('const sidebar = tab.playwright.locator("#documents-sidebar-list");', ''))
            subprocess.run([node, "-e", attachment_test], check=True)
        else:
            print("SKIP category JavaScript runtime fixture: Node.js unavailable")
        expect_failure(
            lambda: checker.build_cua_sync_action(
                upload, "http://localhost:8000", "221", "CHARLS", "025", "家庭支持",
                "025 CHARLS 家庭支持", create=True, directory_tag="medical",
            ),
            "cannot be combined",
        )
        expect_failure(
            lambda: checker.build_cua_sync_action(
                upload, "http://localhost:8000", "", "CHARLS", "025", "家庭支持",
                "025 CHARLS 家庭支持", create=True,
            ),
            "requires --website-title and --directory-tag",
        )
        expect_failure(
            lambda: checker.build_cua_sync_action(
                upload, "localhost:8000", "221", "CHARLS", "025", "家庭支持"
            ),
            "absolute http or https URL",
        )
        expect_failure(
            lambda: checker.build_cua_sync_action(
                upload, "http://localhost:8000", "0", "CHARLS", "025", "家庭支持"
            ),
            "positive integer",
        )
        expect_failure(
            lambda: checker.build_cua_sync_action(
                upload, "http://localhost:8000", "221", "CHARLS", "025", "家庭支持",
                "025 CHARLS — Other Topic",
            ),
            "must contain the database and topic name",
        )
        report_path = process / "execution_report.json"
        execution = json.loads(report_path.read_text(encoding="utf-8"))
        assert execution["status"] == "running"
        assert execution["stages"][0]["stage_id"] == "website_preparation"
        assert execution["stages"][1]["stage_id"] == "website_sync"
        assert started["execution"]["started_at"] == execution["stages"][1]["started_at"]
        repeated = json.loads(sync_command(formal, process).stdout)
        assert repeated["execution"] == started["execution"]
        assert len(json.loads(report_path.read_text(encoding="utf-8"))["stages"]) == 2
        assert {name: (formal / name).read_bytes() for name in files.values()} == unchanged
        assert (process / checker.REPORT_NAME).read_bytes() == readiness_bytes

        (formal / files["note"]).write_text(
            "## 摘要导读\n"
            "修改后的笔记仍然完整说明调查对象、问题内容和分析变量的生成方式。\n\n"
            "## 定义\n",
            encoding="utf-8",
        )
        expect_failure(
            lambda: checker.validate_audit(formal, process, "025"),
            "audit is stale",
        )
        expect_failure(
            lambda: checker.verify_existing_readiness(formal, process, "025"),
            "audit is stale",
        )
        expect_failure(
            lambda: checker.verify_existing_readiness(formal, process, "025", without_data_attachment=True),
            "audit is stale",
        )
        report_bytes_before_failed_preflight = report_path.read_bytes()
        failed = sync_command(formal, process, ok=False)
        assert "audit is stale" in failed.stderr
        assert report_path.read_bytes() == report_bytes_before_failed_preflight
        (formal / files["note"]).write_bytes(unchanged[files["note"]])

        initialize_fixture_audit(checker, formal, process, "025", files, overwrite=True)
        complete_audit(checker, audit_path)
        audit = checker.json.loads(audit_path.read_text(encoding="utf-8"))
        public_r_scope = next(
            scope
            for scope in audit["scopes"]
            if scope["name"] == "public_r_comments"
        )
        public_r_scope["code_walkthrough"] = []
        checker.write_json(audit_path, audit)
        expect_failure(
            lambda: checker.validate_audit(formal, process, "025"),
            "public R code walkthrough is required",
        )

        initialize_fixture_audit(checker, formal, process, "025", files, overwrite=True)
        complete_audit(checker, audit_path)
        audit = checker.json.loads(audit_path.read_text(encoding="utf-8"))
        audit["scopes"] = audit["scopes"][:-1]
        checker.write_json(audit_path, audit)
        expect_failure(
            lambda: checker.validate_audit(formal, process, "025"),
            "scopes mismatch",
        )

        initialize_fixture_audit(checker, formal, process, "025", files, overwrite=True)
        complete_audit(checker, audit_path)
        audit = checker.json.loads(audit_path.read_text(encoding="utf-8"))
        audit["unresolved_issues"] = ["文献边界仍未核清"]
        checker.write_json(audit_path, audit)
        expect_failure(
            lambda: checker.validate_audit(formal, process, "025"),
            "unresolved_issues must be empty",
        )

        initialize_fixture_audit(checker, formal, process, "025", files, overwrite=True)
        complete_audit(checker, audit_path)
        checker.initialize_reader_review(
            formal, process, "025", files["note"]
        )
        complete_reader_review(
            checker,
            formal,
            process,
            reviewer="definition task full-text pass",
        )
        expect_failure(
            lambda: checker.validate_audit(formal, process, "025"),
            "must differ from the author reviewer",
        )

        complete_reader_review(checker, formal, process)
        reader_path = process / checker.READER_REVIEW_NAME
        original_reader = reader_path.read_bytes()
        (formal / files["analysis_db"]).write_bytes(b"changed data fixture")
        result = initialize_fixture_audit(checker,
            formal, process, "025", files, overwrite=True, preserve_reader=True
        )
        assert result["reader_review_preserved"]
        assert reader_path.read_bytes() == original_reader
        assert not (process / checker.REPORT_NAME).exists()
        complete_audit(checker, audit_path)
        checker.validate_audit(formal, process, "025")

        note_path = formal / files["note"]
        original_note = note_path.read_bytes()
        note_path.write_bytes(original_note + b"\nchanged reader text\n")
        expect_failure(
            lambda: initialize_fixture_audit(checker,
                formal, process, "025", files, overwrite=True, preserve_reader=True
            ),
            "final note changed",
        )
        note_path.write_bytes(original_note)
        reader = checker.json.loads(reader_path.read_text(encoding="utf-8"))
        reader["blocks"] = reader["blocks"][:-1]
        checker.write_json(reader_path, reader)
        expect_failure(
            lambda: checker.validate_audit(formal, process, "025"),
            "blocks must match the final visible note in order",
        )

        checker.initialize_impact(process, "025", overwrite=True)
        bad_copy = formal / checker.READER_COPY_NAME
        bad_copy.write_text(
            "## 摘要导读\n这里只有概括，没有核对过的原题。\n\n"
            "## Criteria\n定义规则。\n\n"
            "## 小book提示\n主题边界。\n\n"
            "## 参考资料说明\n材料支持的事实和边界。\n",
            encoding="utf-8",
        )
        bad_impact_path = process / checker.IMPACT_NAME
        bad_impact = checker.json.loads(
            bad_impact_path.read_text(encoding="utf-8")
        )
        bad_impact["schema_version"] = 2
        bad_impact["surfaces"] = [{"name": n, "label": label} for n, label in checker.REQUIRED_IMPACT_SURFACES]
        bad_impact["status"] = checker.IMPACT_PASS_STATUS
        bad_impact["reviewed_at"] = "2026-08-12T05:00:00+08:00"
        bad_impact["reviewer"] = "definition change reviewer"
        bad_impact["change_summary"] = "新增父母支持问卷题组并改变综合变量的组成范围。"
        bad_impact["changed_dimensions"] = ["questionnaire_scope"]
        bad_impact["question_groups"] = [
            {
                "name": "从父母获得经济支持",
                "periods": ["2011"],
                "respondent": "家庭问卷答题人与配偶",
                "official_source": "2011 年官方家户问卷，第 48 页",
                "question_mode": "verified_quote",
                "question_text": "过去一年是否从父母获得经济支持？",
                "paraphrase_reason": "",
                "definition_use": "用于判断是否发生父母支持",
                "draft_location": "摘要导读 > 2011 年",
                "result": "pass",
            }
        ]
        for surface in bad_impact["surfaces"]:
            surface["result"] = "pass"
            surface["evidence"] = (
                f"已核对 {surface['label']}，并记录实际影响和同步范围。"
            )
        checker.write_json(bad_impact_path, bad_impact)
        expect_failure(
            lambda: checker.validate_impact(formal, process, "025"),
            "text is not present",
        )

    print("definition readability gate fixtures PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
