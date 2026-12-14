"""Verify mechanical delivery conditions; preserve legacy author-review records."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_reader_copy import Document, validate_note, normalized, route_matches, uncoded_jump_descriptions
from definition_display import resolve_display_policy
from questionnaire_groups import period_keys, original_options, question_matches, unverified_question_periods
from questionnaire_groups import validate_shared_option_rows
from questionnaire_groups import question_identity, validate_display_titles
from questionnaire_display import original_option_comparison, validate_uncoded_reference, validate_following_option_evidence
from questionnaire_display import validate_display_sequence, display_route_destination
from questionnaire_display import (requires_questionnaire_display, display_question, display_answers, cross_period_options,
    shared_question_info, referenced_options, referenced_jump_options,
    rendered_when_matches, jump_descriptions, is_plain_paraphrase, validate_paraphrase, validate_paraphrase_display)


def is_question_instruction(attrs: dict) -> bool:
    return (attrs.get("data-summary-question-instruction") == "true"
            or attrs.get("data-summary-question-detail-role") == "instruction")


AUDIT_NAME = "readability_audit.json"
READER_REVIEW_NAME = "reader_comprehension_review.json"
READER_INPUT_NAME = "ordinary_reader_input.md"
REPORT_NAME = "publish_readiness.json"
RESULT_CHECK_NAME = "result_check.json"
IMPACT_NAME = "definition_change_impact.json"
READER_COPY_NAME = "文案.md"
SOURCE_RECORD_NAME = "definition_search_record.json"
PASS_STATUS = "FULL_TEXT_READABILITY_PASS"
IMPACT_PASS_STATUS = "CHANGE_IMPACT_PASS"
READER_REVIEW_PASS_STATUS = "READER_COMPREHENSION_PASS"
AUDIT_SCHEMA_VERSION = 7
ARTIFACT_STATUS = "ARTIFACTS_BOUND"
REVIEW_POLICY = "execution_first_v1"
IMPACT_SCHEMA_VERSION = 3
IMPACT_SCOPE_STATUS = "CHANGE_SCOPE_RECORDED"
READER_REVIEW_SCHEMA_VERSION = 2
LEGACY_READER_REVIEW_SCHEMA_VERSION = 1
REQUIRED_ARTIFACTS = (
    "note",
    "public_r",
    "analysis_db",
    "analysis_codebook",
)
REQUIRED_SCOPES = (
    ("title_summary", "标题、摘要导读与全文开场"),
    ("definition_logic", "定义关系、共同背景、问卷变化与逐项判定"),
    ("criteria", "全部变量的 Criteria 与跳题、补零、缺失边界"),
    ("insight_card", "小book提示的实际语义"),
    ("references", "文献逐条支持边界"),
    ("public_r_comments", "公开 R 的大框架、局部说明与零基础读者理解链"),
    (
        "labels_charts",
        "定义表、标签、Easy.label、mapping、codebook、定义卡与图表文字",
    ),
    ("full_note_flow", "按最终顺序从头到尾完整通读"),
)
REQUIRED_IMPACT_SURFACES = (
    ("title_summary", "标题与摘要"),
    ("source_questions", "问卷原题"),
    ("definition_table", "定义表与变量顺序"),
    ("criteria", "全部 Criteria"),
    ("insight_card", "小book提示"),
    ("public_r", "公开 R"),
    ("mapping_codebook", "mapping 与 codebook"),
    ("cards_charts_attachments", "定义卡、图表与附件"),
)


def fail(message: str) -> None:
    raise ValueError(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def write_json(path: Path, payload: dict) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def normalized_evidence_text(value: object) -> str:
    return re.sub(r"[^0-9A-Za-z\u3400-\u9fff]+", "", str(value)).casefold()


def normalized_period(value: object) -> str:
    return normalized_evidence_text(value).replace("年", "").replace("期", "")


def question_block_text(node) -> str:
    # Question/detail spans are separate visible blocks even when their HTML
    # has no whitespace between closing and opening tags.
    return "\n".join(child if isinstance(child, str) else child.text()
                     for child in node.children)


class QuestionnaireMarkupParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[dict] = []
        self.current_section: dict | None = None
        self.section_depth = 0
        self.current_line: dict | None = None
        self.line_depth = 0
        self.question_id_depth: int | None = None
        self.question_id_parts: list[str] = []
        self.current_note: dict | None = None
        self.note_depth = 0
        self.note_title_depth: int | None = None
        self.note_title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if self.current_section is None:
            if tag == "section" and values.get("data-raw-source-period"):
                self.current_section = {
                    "period": values["data-raw-source-period"],
                    "label": values.get("data-label", ""),
                    "module": values.get("data-questionnaire-module", ""),
                    "lines": [],
                    "period_notes": [],
                }
                self.section_depth = 1
            return

        self.section_depth += 1
        if self.current_note is None:
            if values.get("data-summary-period-note") == "true":
                self.current_note = {"text_parts": []}
                self.note_depth = 1
        else:
            self.note_depth += 1
        if (
            self.current_note is not None
            and values.get("data-summary-period-note-title") == "true"
        ):
            self.note_title_depth = self.note_depth
            self.note_title_parts = []

        if self.current_line is None:
            if values.get("data-summary-questionnaire-line") == "true":
                self.current_line = {
                    "text_parts": [],
                    "question_ids": [],
                    "option_count": 0,
                    "instruction_count": 0,
                }
                self.line_depth = 1
        else:
            self.line_depth += 1

        if self.current_line is None:
            return
        if values.get("data-summary-question-id") == "true":
            self.question_id_depth = self.line_depth
            self.question_id_parts = []
        if values.get("data-summary-question-option") == "true":
            self.current_line["option_count"] += 1
        if is_question_instruction(values):
            self.current_line["instruction_count"] += 1

    def handle_data(self, data: str) -> None:
        if self.current_note is not None:
            self.current_note["text_parts"].append(data)
            if self.note_title_depth is not None:
                self.note_title_parts.append(data)
        if self.current_line is None:
            return
        self.current_line["text_parts"].append(data)
        if self.question_id_depth is not None:
            self.question_id_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self.current_section is None:
            return
        if self.current_note is not None:
            if self.note_title_depth == self.note_depth:
                self.current_note["title"] = "".join(self.note_title_parts).strip()
                self.note_title_depth = None
                self.note_title_parts = []
            self.note_depth -= 1
            if self.note_depth == 0:
                self.current_note["text"] = "".join(
                    self.current_note.pop("text_parts")
                ).strip()
                self.current_section["period_notes"].append(self.current_note)
                self.current_note = None

        if self.current_line is not None:
            if self.question_id_depth == self.line_depth:
                question_id = "".join(self.question_id_parts).strip()
                if question_id:
                    self.current_line["question_ids"].append(question_id)
                self.question_id_depth = None
                self.question_id_parts = []
            self.line_depth -= 1
            if self.line_depth == 0:
                self.current_line["text"] = "".join(
                    self.current_line.pop("text_parts")
                ).strip()
                self.current_section["lines"].append(self.current_line)
                self.current_line = None

        self.section_depth -= 1
        if self.section_depth == 0:
            self.sections.append(self.current_section)
            self.current_section = None


def validate_questionnaire_rendering(
    formal_dir: Path,
    process_dir: Path,
    note_relative_path: str,
) -> dict:
    record_path = process_dir / SOURCE_RECORD_NAME
    if not record_path.is_file():
        return {"status": "not_applicable", "reason": "source record not present"}
    record = json.loads(record_path.read_text(encoding="utf-8-sig"))
    if record.get("schema_version", 0) < 6:
        return {"status": "not_applicable", "reason": "legacy source record"}
    evidence = record.get("questionnaire_evidence")
    if not isinstance(evidence, list):
        fail("source record questionnaire_evidence must be a list")
    validate_display_titles(evidence)
    evidence_count = len(evidence)
    evidence = [item for item in evidence if requires_questionnaire_display(item)]

    note_path = (formal_dir / note_relative_path).resolve()
    try:
        note_path.relative_to(formal_dir.resolve())
    except ValueError:
        fail("questionnaire note path leaves the formal directory")
    parser = QuestionnaireMarkupParser()
    note_text = note_path.read_text(encoding="utf-8-sig")
    parser.feed(note_text)
    document = Document(note_text).root
    # Normalize only the in-memory checking view; the published heading stays
    # short and its per-period identifiers remain visible in the following note.
    for section in parser.sections:
        for line in section["lines"]:
            line["question_ids"] = [question_identity(identifier, line["text"])
                                    for identifier in line["question_ids"]]
    for node in document.find(lambda e: e.attrs.get("data-summary-questionnaire-line") == "true"):
        original_text = node.text()
        for heading in node.find(lambda e: e.attrs.get("data-summary-question-id") == "true"):
            heading.attrs["data-check-display-id"] = heading.text().strip()
            heading.children = [question_identity(heading.text().strip(), original_text)]
    def display_id(heading):
        return heading.attrs["data-check-display-id"]
    sections: dict[str, list[dict]] = {}
    for section in parser.sections:
        scope_errors = unverified_question_periods(section["label"],
            [identifier for line in section["lines"] for identifier in line["question_ids"]], evidence, section.get("module", ""),
            [x.get("period", "") for x in record.get("questionnaire_coverage", []) if x.get("status") != "not_applicable"])
        if scope_errors:
            fail(scope_errors[0])
        keys = {
            normalized_period(value)
            for value in (section["period"], section["label"])
            if normalized_period(value)
        }
        keys.update(period_keys(section["label"], [x.get("period", "") for x in record.get("questionnaire_coverage", []) if x.get("status") != "not_applicable"]))
        for key in keys:
            sections.setdefault(key, []).append(section)

    rendered_pairs: set[tuple[str, str]] = set()
    validated_periods: set[str] = set()
    cross_periods = []
    for period_node in document.find(lambda e: bool(e.attrs.get("data-raw-source-period"))):
        entries = []
        scoped_entries = []
        identities = {}
        for question_node in period_node.find(lambda e: e.attrs.get("data-summary-questionnaire-line") == "true"):
            ids = list(question_node.find(lambda e: e.attrs.get("data-summary-question-id") == "true"))
            if ids:
                entries.append((display_id(ids[0]), [o.text() for o in question_node.find(
                    lambda e: e.attrs.get("data-summary-question-option") == "true")]))
                scoped_entries.append((*entries[-1], question_block_text(question_node)))
                identities[display_id(ids[0])] = ids[0].text().strip()
        validate_following_option_evidence(
            period_node.attrs.get("data-label", period_node.attrs["data-raw-source-period"]),
            period_node.attrs.get("data-questionnaire-module", ""), scoped_entries, evidence,
            [x.get("period", "") for x in record.get("questionnaire_coverage", []) if x.get("status") != "not_applicable"], identities=identities)
        design = "\n".join(n.text() for n in period_node.find(lambda e: e.attrs.get("data-summary-period-note") == "true"))
        cross_periods.append((period_node.attrs.get("data-label", period_node.attrs["data-raw-source-period"]), entries, design,
                              period_node.attrs.get("data-questionnaire-module", "")))
    for index, item in enumerate(evidence, start=1):
        field = f"questionnaire_evidence[{index}]"
        if item.get("rendered_in_copy") is not True:
            fail(f"{field} is not marked as rendered in the final copy")
        locator = str(item.get("copy_locator", ""))
        if not locator.strip():
            fail(f"{field}.copy_locator is empty")
        if re.search(
            r"待写入|待补|尚未写入|未写入|\bTODO\b|\bTBD\b|\bpending\b",
            locator,
            re.IGNORECASE,
        ):
            fail(f"{field}.copy_locator still describes unfinished copy")
        if is_plain_paraphrase(item):
            validate_paraphrase(item)
        if is_plain_paraphrase(item) and (item.get("display") or {}).get("presentation") != "question":
            blocks = [{"label": section["label"], "module": section.get("module", ""),
                       "design_count": len(section["period_notes"]),
                       "design_title": section["period_notes"][0].get("title") if section["period_notes"] else None,
                       "design": "\n".join(note["text"] for note in section["period_notes"])}
                      for section in parser.sections]
            validate_paraphrase_display(item, blocks, normalized_evidence_text, evidence)
            rendered_pairs.update((item.get("evidence_id", str(index)), str(period)) for period in item["periods"])
            continue
        question_id = str(item.get("question_id", "")).strip()
        display_text, display_instructions = display_question(item, record)
        question_text = normalized_evidence_text(display_text)
        periods = item.get("periods")
        if not (question_id or item.get("question_variable")) or not question_text or not isinstance(periods, list):
            fail(f"{field} lacks question id or variable, question text, or periods")
        expected_options, expected_jumps = display_answers(item, record)

        for period in periods:
            period_key = normalized_period(period)
            matches = [s for s in sections.get(period_key, [])
                       if any(question_matches(identifier, question_id, period, item) for line in s["lines"] for identifier in line["question_ids"])
                       and (not item.get("questionnaire_module") or s.get("module") == item["questionnaire_module"])]
            if not matches:
                if sections.get(period_key):
                    fail(f"final note period {period} does not render question {question_id}")
                fail(f"final note has no questionnaire period section for {period}")
            if len(matches) > 1:
                fail(f"final note renders questionnaire period {period} more than once")
            section = matches[0]
            if section["period"] not in validated_periods:
                period_notes = section["period_notes"]
                if len(period_notes) != 1:
                    fail(
                        f"final note period {period} must contain exactly one "
                        "questionnaire design note"
                    )
                if period_notes[0].get("title") not in {"问卷设计", "问卷设计变化"}:
                    fail(
                        f"final note period {period} questionnaire design note "
                        "must be titled 问卷设计 or 问卷设计变化"
                    )
                validated_periods.add(section["period"])
            if any(
                question_text in normalized_evidence_text(note.get("text", ""))
                for note in section["period_notes"]
            ):
                fail(
                    f"final note period {period} duplicates the complete text of "
                    f"{question_id} outside the structured questionnaire block"
                )
            question_lines = [
                line
                for line in section["lines"]
                if any(question_matches(identifier, question_id, period, item) for identifier in line["question_ids"])
            ]
            if not question_lines:
                fail(f"final note period {period} does not render question {question_id}")
            matching_lines = [
                line
                for line in question_lines
                if question_text in normalized_evidence_text(line["text"])
            ]
            if not matching_lines:
                fail(f"final note period {period} does not contain the complete text of {question_id}")
            if len(matching_lines) > 1:
                fail(f"final note period {period} renders question {question_id} more than once")
            line = matching_lines[0]
            visible = normalized_evidence_text(line["text"] + " " + " ".join(n["text"] for n in section["period_notes"]))
            for instruction in display_instructions:
                if normalized_evidence_text(instruction) not in visible:
                    fail(f"final note period {period} omits display instruction for {question_id}")
            period_nodes = list(document.find(lambda e: e.attrs.get("data-raw-source-period") == section["period"]))
            question_nodes = list(period_nodes[0].find(lambda e: e.attrs.get("data-summary-questionnaire-line") == "true"))
            node = next(e for e in question_nodes if any(
                question_matches(q.text(), question_id, period, item)
                for q in e.find(lambda q: q.attrs.get("data-summary-question-id") == "true")
            ))
            options = list(node.find(lambda e: e.attrs.get("data-summary-question-option") == "true"))
            entries = []
            for entry in question_nodes:
                entry_ids = list(entry.find(lambda e: e.attrs.get("data-summary-question-id") == "true"))
                if entry_ids:
                    entries.append((display_id(entry_ids[0]), [o.text() for o in entry.find(
                        lambda e: e.attrs.get("data-summary-question-option") == "true")], question_block_text(entry)))
            visible_id = next(display_id(q) for q in node.find(lambda q: q.attrs.get("data-summary-question-id") == "true"))
            shared_options, shared_routes = shared_question_info(
                section["period_notes"][0]["text"] + "\n" + "\n".join(entry["text"] for entry in section["lines"]),
                visible_id, [entry[0] for entry in entries])
            node_index = question_nodes.index(node)
            next_ids = list(question_nodes[node_index + 1].find(lambda q: q.attrs.get("data-summary-question-id") == "true")) if node_index + 1 < len(question_nodes) else []
            validate_display_sequence(item, next_ids[0].text().strip() if next_ids else None, period, evidence)
            referenced = referenced_options(question_block_text(node), visible_id, entries)
            jump_entries = []
            for entry in question_nodes:
                entry_ids = list(entry.find(lambda e: e.attrs.get("data-summary-question-id") == "true"))
                option_rows = []
                for row in entry.find(lambda e: e.attrs.get("data-summary-question-detail") == "true"):
                    for option in row.find(lambda e: e.attrs.get("data-summary-question-option") == "true"):
                        option_rows.append({"text": option.text(), "jump": " ".join(
                            e.text() for e in row.find(lambda e: is_question_instruction(e.attrs)))})
                if entry_ids:
                    jump_entries.append((display_id(entry_ids[0]), option_rows, question_block_text(entry)))
            inherited_jumps = referenced_jump_options(visible_id, jump_entries)
            cross_options = cross_period_options(question_block_text(node), section["label"], question_id,
                                                 [p[:3] for p in cross_periods if p[3] == section.get("module", "")])
            if "uncoded_options" in item and (cross_options or shared_options):
                fail(f"final note period {period} uncoded_options does not support shared or cross-period references")
            if "uncoded_options" in item and referenced:
                validate_uncoded_reference(item, record, period, visible_id, entries)
            if cross_options and (options or referenced or shared_options):
                fail(f"final note period {period} repeats or ambiguously references cross-period options for {question_id}")
            if expected_jumps and line["instruction_count"] < 1 and not (shared_routes or inherited_jumps):
                fail(f"final note period {period} omits jump instructions for {question_id}")
            if referenced and options:
                own_rows = next((rows for identifier, rows, _ in jump_entries if identifier == visible_id), [])
                validate_shared_option_rows(referenced, own_rows)
            if item.get("response_type") == "closed_options" and not (shared_options or referenced or cross_options) and len(options) < len(expected_options):
                fail(f"final note period {period} omits options for {question_id}")
            if shared_options and options:
                fail(f"final note repeats common options for {question_id}")
            option_text = cross_options or shared_options or original_options(referenced or [option.text() for option in options], section["period_notes"][0]["text"] + "\n" + node.text(), period)
            if item.get("response_type") == "closed_options":
                expected_text = [normalized(value) for value in original_option_comparison(item, expected_options)]
                if [normalized(option) for option in option_text] != expected_text:
                    fail(f"final note period {period} option values/labels/order differ for {question_id}; expected={expected_text!r}; actual={[normalized(option.text()) for option in options]!r}")
            for jump in expected_jumps:
                own_rows = next((rows for identifier, rows, _ in jump_entries if identifier == visible_id), [])
                rows = own_rows if referenced else [{"text": raw, "jump": row["jump"]} for row, raw in zip(own_rows, option_text)]
                instructions = [e.text() for e in node.find(lambda e: is_question_instruction(e.attrs))]
                descriptions = jump_descriptions(jump["when"], rows, instructions)
                descriptions += [r["destination"] for r in shared_routes if rendered_when_matches(jump["when"], r["when"])]
                descriptions += jump_descriptions(jump["when"], inherited_jumps, [])
                if "uncoded_options" in item and item["skip_logic"][jump["source_index"]]["kind"] == "option_skip":
                    descriptions = uncoded_jump_descriptions(item, expected_jumps, rows, jump["when"])
                destination = display_route_destination(jump["destination"], item, record, period)
                if not any(route_matches(destination, text, period,
                                         allow_topic_exit=jump.get('presentation') == 'topic_exit',
                                         uncoded_when=jump["when"] if "uncoded_options" in item else None)
                           for text in descriptions):
                    fail(f"final note period {period} route differs for {question_id}: {jump['when']} -> {jump['destination']}")
            rendered_pairs.add((question_id or item.get("question_variable"), str(period)))

    return {
        "status": "QUESTIONNAIRE_RENDERING_PASS",
        "source_record": {
            "path": SOURCE_RECORD_NAME,
            "sha256": sha256_file(record_path),
        },
        "question_count": len(evidence),
        "research_question_count": evidence_count,
        "omitted_question_count": evidence_count - len(evidence),
        "rendered_question_periods": len(rendered_pairs),
    }


def relative_artifact(formal_dir: Path, value: str, role: str) -> dict:
    path = Path(value)
    if not path.is_absolute():
        path = formal_dir / path
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(formal_dir.resolve())
    except ValueError:
        fail(f"{role} must be inside the formal topic directory")
    if not resolved.is_file():
        fail(f"{role} does not exist: {resolved}")
    return {
        "path": relative.as_posix(),
        "sha256": sha256_file(resolved),
    }


def initialize_impact(
    process_dir: Path,
    topic_id: str,
    overwrite: bool = False,
    question_group_names: list[str] | None = None,
) -> dict:
    process_dir = process_dir.resolve()
    process_dir.mkdir(parents=True, exist_ok=True)
    impact_path = process_dir / IMPACT_NAME
    if impact_path.exists() and not overwrite:
        fail(f"{IMPACT_NAME} already exists; use --overwrite for a new change")
    previous = json.loads(impact_path.read_text(encoding="utf-8-sig")) if impact_path.exists() else {}
    payload = {
        "schema_version": IMPACT_SCHEMA_VERSION,
        "topic_id": topic_id.zfill(3),
        "status": IMPACT_SCOPE_STATUS,
        "change_summary": "",
        "changed_dimensions": [],
        "question_groups": [
            {"name": name, "periods": [], "respondent": "", "official_source": "",
             "definition_use": "", "draft_location": "", "question_mode": "",
             "question_text": ""}
            for name in (question_group_names or [])
        ],
        "question_groups_not_applicable_reason": "",
        "unresolved_issues": previous.get("unresolved_issues", []),
    }
    write_json(impact_path, payload)
    for stale_name in (REPORT_NAME,):
        stale_path = process_dir / stale_name
        if stale_path.exists():
            stale_path.unlink()
    return {
        "ok": True,
        "status": "CHANGE_SCOPE_CREATED",
        "impact": str(impact_path),
    }


def validate_impact(formal_dir: Path, process_dir: Path, topic_id: str) -> dict:
    formal_dir = formal_dir.resolve()
    process_dir = process_dir.resolve()
    impact_path = process_dir / IMPACT_NAME
    if not impact_path.is_file():
        fail(
            f"{IMPACT_NAME} does not exist; initialize and complete the change "
            "impact checklist before formal generation"
        )
    with impact_path.open("r", encoding="utf-8-sig") as handle:
        impact = json.load(handle)
    expected_topic = topic_id.zfill(3)
    if impact.get("schema_version") not in (2, IMPACT_SCHEMA_VERSION):
        fail(
            "definition change impact schema_version must be "
            f"{IMPACT_SCHEMA_VERSION}"
        )
    if str(impact.get("topic_id", "")).zfill(3) != expected_topic:
        fail(f"definition change impact topic_id must be {expected_topic}")
    legacy_impact = impact.get("schema_version") == 2
    expected_status = IMPACT_PASS_STATUS if legacy_impact else IMPACT_SCOPE_STATUS
    if impact.get("status") != expected_status:
        fail(f"definition change impact status must be {expected_status}")
    reviewed_at = validate_iso_datetime(impact.get("reviewed_at")) if legacy_impact else None
    reviewer = nonempty_text(impact.get("reviewer"), "impact reviewer", 3) if legacy_impact else None
    change_summary = nonempty_text(
        impact.get("change_summary"), "change_summary", 20 if legacy_impact else 1
    )
    dimensions = impact.get("changed_dimensions")
    if not isinstance(dimensions, list) or not dimensions:
        fail("changed_dimensions must be a non-empty list")
    if any(not isinstance(item, str) or not item.strip() for item in dimensions):
        fail("every changed_dimensions item must be non-empty text")

    copy_path = formal_dir / READER_COPY_NAME
    if not copy_path.is_file():
        fail(f"{READER_COPY_NAME} does not exist in the formal topic directory")
    copy_text = copy_path.read_text(encoding="utf-8-sig")
    source_path = process_dir / SOURCE_RECORD_NAME
    source_record = json.loads(source_path.read_text(encoding="utf-8-sig")) if source_path.is_file() else None
    policy = resolve_display_policy(copy_text, record=source_record)
    required_headings = ["## 摘要导读", "## 小book提示", "## Criteria"]
    for heading in required_headings:
        if heading not in copy_text:
            fail(f"reader copy is missing required heading: {heading}")

    groups = impact.get("question_groups")
    if not isinstance(groups, list):
        fail("question_groups must be a list")
    if not groups:
        nonempty_text(
            impact.get("question_groups_not_applicable_reason"),
            "question_groups_not_applicable_reason",
            20 if legacy_impact else 1,
        )
    seen_groups: set[tuple[str, tuple[str, ...]]] = set()
    for index, group in enumerate(groups, start=1):
        if not isinstance(group, dict):
            fail(f"question group {index} must be an object")
        name = nonempty_text(group.get("name"), f"question group {index} name", 2 if legacy_impact else 1)
        periods = group.get("periods")
        if not isinstance(periods, list) or not periods:
            fail(f"question group {index} periods must be a non-empty list")
        normalized_periods = tuple(str(item).strip() for item in periods)
        if any(not item for item in normalized_periods):
            fail(f"question group {index} periods contain empty values")
        key = (name, normalized_periods)
        if key in seen_groups:
            fail(f"duplicate question group: {name} / {normalized_periods}")
        seen_groups.add(key)
        nonempty_text(group.get("respondent"), f"question group {index} respondent", 2 if legacy_impact else 1)
        nonempty_text(
            group.get("official_source"), f"question group {index} official_source", 8 if legacy_impact else 1
        )
        nonempty_text(
            group.get("definition_use"), f"question group {index} definition_use", 8 if legacy_impact else 1
        )
        nonempty_text(
            group.get("draft_location"), f"question group {index} draft_location", 4 if legacy_impact else 1
        )
        mode = group.get("question_mode")
        if mode not in ("verified_quote", "verified_translation", "plain_paraphrase"):
            fail(
                f"question group {index} question_mode must be verified_quote "
                "or verified_translation or plain_paraphrase"
            )
        question_text = nonempty_text(
            group.get("question_text"), f"question group {index} question_text", 8 if legacy_impact else 1
        )
        if question_text not in copy_text:
            fail(
                f"question group {index} text is not present in {READER_COPY_NAME}: "
                f"{name}"
            )
        if mode == "plain_paraphrase":
            nonempty_text(
                group.get("paraphrase_reason"),
                f"question group {index} paraphrase_reason",
                12 if legacy_impact else 1,
            )
        if legacy_impact and group.get("result") != "pass":
            fail(f"question group {index} result must be pass")

    if legacy_impact:
        surfaces = impact.get("surfaces")
        if not isinstance(surfaces, list):
            fail("impact surfaces must be a list")
        surface_names = [item.get("name") for item in surfaces if isinstance(item, dict)]
        required_names = [name for name, _ in REQUIRED_IMPACT_SURFACES]
        if len(surface_names) != len(set(surface_names)) or set(surface_names) != set(
            required_names
        ):
            fail("impact surfaces do not match the required change surfaces")
        surface_evidence_owners: dict[str, str] = {}
        for item in surfaces:
            name = item["name"]
            if item.get("result") != "pass":
                fail(f"impact surface {name} result must be pass")
            evidence_text = nonempty_text(
                item.get("evidence"), f"impact surface {name} evidence", 20
            )
            normalized_evidence = normalized_visible_text(evidence_text)
            if normalized_evidence in surface_evidence_owners:
                fail(
                    f"impact surfaces {surface_evidence_owners[normalized_evidence]} "
                    f"and {name} reuse the same evidence"
                )
            surface_evidence_owners[normalized_evidence] = name
    unresolved = impact.get("unresolved_issues")
    if not isinstance(unresolved, list):
        fail("impact unresolved_issues must be a list")
    if unresolved:
        fail("impact unresolved_issues must be empty before formal generation")
    return {
        "path": IMPACT_NAME,
        "sha256": sha256_file(impact_path),
        "reviewed_at": reviewed_at,
        "reviewer": reviewer,
        "change_summary": change_summary,
        "changed_dimensions": [item.strip() for item in dimensions],
        "question_group_count": len(groups),
        "reader_copy": {
            "path": READER_COPY_NAME,
            "sha256": sha256_file(copy_path),
        },
    }


def validate_result_check(formal_dir: Path, process_dir: Path, artifacts: dict) -> dict:
    path = process_dir / RESULT_CHECK_NAME
    if not path.is_file():
        fail("完整结果检查缺失：先运行输出检查器 --complete，保存 result_check.json")
    record = json.loads(path.read_text(encoding="utf-8-sig"))
    if (record.get("ok") is not True or record.get("scope") != "complete"
            or record.get("status") != "MACHINE_CHECK_PASS"
            or not record.get("checks") or not all(item.get("ok") is True for item in record["checks"])):
        fail("result_check.json 不是完整结果检查通过记录")
    recorded = record.get("artifacts", {})
    mode = record.get('validation_mode')
    historical = mode in {'period_display', 'copy_sections'}
    if historical:
        if not isinstance(record.get(mode), dict) or not record[mode]:
            fail('历史检查模式缺少对应证据')
    elif 'copy_sections' in record or 'period_display' in record:
        fail('历史检查证据与检查模式不一致')
    if not historical:
        from result_check_binding import validate_binding
        validate_binding(record, Path(__file__).parent)
    source_path = process_dir / SOURCE_RECORD_NAME
    if not source_path.is_file() or record.get("source_sha256") != sha256_file(source_path):
        fail("结果检查的来源方案已变化")
    for artifact in artifacts.values():
        if recorded.get(artifact["path"]) != artifact["sha256"]:
            fail("结果检查不属于当前成果：" + artifact["path"])
    for name, expected in recorded.items():
        target = (formal_dir / name).resolve()
        if target.parent != formal_dir.resolve() or not target.is_file() or sha256_file(target) != expected:
            fail("结果检查的输入或产物已变化：" + name)
    if record.get('validation_mode') == 'period_display':
        from legacy_delivery_checks import validate_period_result
        try:
            validate_period_result(record, formal_dir, process_dir)
        except (ValueError, OSError, KeyError) as exc:
            fail('周期展示局部验证无效：' + str(exc))
    elif record.get('validation_mode') == 'copy_sections' or 'copy_sections' in record:
        from legacy_delivery_checks import validate_text_result
        try:
            validate_text_result(record, formal_dir, process_dir)
        except (ValueError, OSError, KeyError) as exc:
            fail('局部文案检查复用无效：' + str(exc))
    result = {"path": RESULT_CHECK_NAME, "sha256": sha256_file(path), "scope": "complete"}
    if historical:
        result["historical_validation"] = "PRESERVED_NOT_REVALIDATED"
    return result


def normalized_visible_text(text: str) -> str:
    text = re.sub(r"(?is)<style\b.*?</style>", " ", text)
    text = re.sub(r"(?is)<script\b.*?</script>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def author_review_text(note_text: str) -> str:
    """Keep full content and fenced code, without loading presentation code."""
    class TextView(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts = []
            self.hidden = 0
            self.links = []

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag in {"style", "script"}:
                self.hidden += 1
            if self.hidden:
                return
            if tag in {"div", "section", "p", "br", "tr", "li", "h1", "h2", "h3", "h4"}:
                self.parts.append("\n")
            if tag == "a":
                self.links.append(values.get("href", ""))
            if tag == "img" and values.get("alt"):
                self.parts.append(values["alt"])

        def handle_endtag(self, tag):
            if tag in {"style", "script"}:
                self.hidden = max(0, self.hidden - 1)
                return
            if self.hidden:
                return
            if tag == "a" and self.links:
                href = self.links.pop()
                if href and not href.startswith("data:"):
                    self.parts.append(f" ({href})")
            self.parts.append("\n" if tag in {"div", "section", "p", "tr", "li"} else " ")

        def handle_data(self, data):
            if not self.hidden:
                self.parts.append(data)

    # R comparison operators inside Markdown fences are not HTML tags.
    parts = re.split(r"(?ms)(^```[^\n]*\n.*?^```[^\n]*$)", note_text)
    output = []
    for index, part in enumerate(parts):
        if index % 2:
            output.append(part)
        else:
            parser = TextView()
            parser.feed(part)
            parser.close()
            output.append("\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip()))
    return "\n\n".join(part for part in output if part.strip()) + "\n"


def first_complete_sentence(text: str) -> str:
    visible = normalized_visible_text(text)
    match = re.match(r".*?[。！？]", visible)
    return match.group(0).strip() if match else visible


def flow_review_text(blocks: list[dict[str, str]]) -> str:
    """Keep one complete ordered anchor per block without duplicating the note."""
    anchors = []
    for block in blocks:
        sentence = first_complete_sentence(block["review_text"])
        if sentence:
            anchors.append(sentence)
    return "\n".join(anchors)


def reader_review_block_sources(
    note_text: str,
    *,
    include_materials: bool = False,
) -> list[dict[str, str]]:
    summary_match = re.search(r"(?m)^##\s+摘要导读\s*$", note_text)
    summary_start = summary_match.end() if summary_match else 0
    summary_end_candidates = [
        position
        for marker in (
            '<div class="raw-source-structure"',
            '<!-- summary-insight-card:start -->',
            '<div class="raw-source-link"',
            "## 定义",
        )
        if (position := note_text.find(marker, summary_start + 1)) >= 0
    ]
    summary_end = min(summary_end_candidates) if summary_end_candidates else len(note_text)
    blocks = [
        {
            "name": "summary_opening",
            "label": "摘要导读首段",
            "review_text": note_text[summary_start:summary_end],
        }
    ]
    period_matches = list(re.finditer(
        r'(?s)<section\s+class="raw-source-period"[^>]*data-label="([^"]+)"[^>]*>(.*?)</section>',
        note_text,
    ))
    seen: set[str] = set()
    for match in period_matches:
        clean_label = html.unescape(match.group(1)).strip()
        if clean_label and clean_label not in seen:
            blocks.append(
                {
                    "name": f"period:{clean_label}",
                    "label": f"时期：{clean_label}",
                    "review_text": match.group(2),
                }
            )
            seen.add(clean_label)
    if not period_matches and 'data-raw-source-structure="true"' in note_text:
        source_match = re.search(
            r'(?s)<div\s+class="raw-source-structure".*?</div>', note_text
        )
        blocks.append({
            "name": "source_structure",
            "label": "原始问卷与来源说明",
            "review_text": source_match.group(0) if source_match else note_text,
        })
    if 'data-summary-insight-card="true"' in note_text:
        insight_match = re.search(
            r'(?s)<!-- summary-insight-card:start -->(.*?)<!-- summary-insight-card:end -->',
            note_text,
        )
        blocks.append({
            "name": "insight_card",
            "label": "小book提示",
            "review_text": insight_match.group(1) if insight_match else note_text,
        })
    definition_matches = list(re.finditer(
        r'<td\s+class="plain-cell">\s*([^<]+?)\s*</td>', note_text
    ))
    for index, match in enumerate(definition_matches):
        clean_variable = html.unescape(match.group(1)).strip()
        if clean_variable and clean_variable not in seen:
            end_candidates = [
                position
                for position in (
                    definition_matches[index + 1].start()
                    if index + 1 < len(definition_matches)
                    else -1,
                    note_text.find("## 参考资料说明", match.end()),
                    note_text.find("## 定义的组分概览", match.end()),
                    note_text.find("## 材料", match.end()),
                )
                if position >= 0
            ]
            end = min(end_candidates) if end_candidates else len(note_text)
            blocks.append(
                {
                    "name": f"definition:{clean_variable}",
                    "label": f"定义变量：{clean_variable}",
                    "review_text": note_text[match.start():end],
                }
            )
            seen.add(clean_variable)
    reader_blocks = list(blocks)
    if include_materials:
        reader_end = len(note_text)
        materials_start = note_text.find("## 材料")
        if materials_start >= 0:
            reader_blocks.append({
                "name": "materials",
                "label": "材料",
                "review_text": note_text[materials_start:reader_end],
            })
    blocks.append({
        "name": "full_note_flow",
        "label": "全文衔接",
        "review_text": flow_review_text(reader_blocks),
    })
    return blocks


def reader_review_blocks(
    note_text: str,
    *,
    include_materials: bool = False,
) -> list[dict[str, str]]:
    return [
        {"name": block["name"], "label": block["label"]}
        for block in reader_review_block_sources(
            note_text,
            include_materials=include_materials,
        )
    ]


def build_reader_input(topic_id: str, note_text: str) -> str:
    blocks = reader_review_block_sources(note_text)
    lines = [
        f"# {topic_id.zfill(3)} 普通读者审阅输入",
        "",
        "请只根据下面依次列出的读者可见内容判断是否容易理解。",
        "不要推测数据、代码、探索记录或作者没有写出的信息。",
    ]
    for block in blocks:
        if block["name"] == "full_note_flow":
            flow_sources = blocks[:-1]
            flow_sentences = [
                line for line in block["review_text"].splitlines() if line.strip()
            ]
            lines.extend([
                "",
                "## 全文衔接",
                "",
                "请结合前面已经按正式顺序列出的全部内容，检查相邻部分是否衔接清楚。",
                "下面只重复每块开头的顺序锚点，不再复制整篇笔记。",
                "",
                *[
                    f"- {source['label']}: {sentence}"
                    for source, sentence in zip(flow_sources, flow_sentences)
                ],
            ])
            continue
        lines.extend([
            "",
            f"## {block['label']}",
            "",
            normalized_visible_text(block["review_text"]),
        ])
        if block["name"] == "summary_opening":
            lines.append("请具体列出这里定义了哪些结果及其组成；成组概念是否明确列出成员？只能回答文字中已交代的内容，缺少时直接指出。")
        elif block["name"].startswith("definition:"):
            lines.append("请分别复述变量含义、关键判断、分类或单位和适用的注意点；指出缺少的信息，不能用其他变量的说明代替。没有独立注意点不算缺项。")
        elif block["name"] == "insight_card":
            lines.append("请说明每段增加了什么主题级解释；若只是重复时期说明或单变量规则，指出重复的具体位置。")
    return "\n".join(lines).rstrip() + "\n"


def initialize_reader_review(
    formal_dir: Path,
    process_dir: Path,
    topic_id: str,
    note: str,
    overwrite: bool = False,
) -> dict:
    formal_dir = formal_dir.resolve()
    process_dir = process_dir.resolve()
    process_dir.mkdir(parents=True, exist_ok=True)
    audit_path = process_dir / AUDIT_NAME
    if not audit_path.is_file():
        fail(f"{AUDIT_NAME} does not exist; the author review must be completed first")
    with audit_path.open("r", encoding="utf-8-sig") as handle:
        audit = json.load(handle)
    if audit.get("schema_version") not in (5, 6, AUDIT_SCHEMA_VERSION):
        fail(
            f"author review schema_version must be {AUDIT_SCHEMA_VERSION}; "
            "initialize a new author review first"
        )
    if audit.get("status") != (ARTIFACT_STATUS if audit.get("schema_version") == 7 else PASS_STATUS):
        fail("artifact binding or historical author review must be completed before reader review")

    note_artifact = relative_artifact(formal_dir, note, "note")
    audited_note = audit.get("artifacts", {}).get("note", {})
    if audited_note != note_artifact:
        fail("author review and reader review must bind the same final note")

    review_path = process_dir / READER_REVIEW_NAME
    if review_path.exists() and not overwrite:
        fail(f"{READER_REVIEW_NAME} already exists; use --overwrite for a new review")
    note_path = formal_dir / note_artifact["path"]
    note_text = note_path.read_text(encoding="utf-8-sig")
    reader_input_path = process_dir / READER_INPUT_NAME
    reader_input_path.write_text(
        build_reader_input(topic_id, note_text),
        encoding="utf-8",
    )
    payload = {
        "schema_version": READER_REVIEW_SCHEMA_VERSION,
        "topic_id": topic_id.zfill(3),
        "status": "DRAFT",
        "reviewed_at": "",
        "reviewer": "",
        "reader_only_confirmation": "",
        "note": note_artifact,
        "blocks": [
            {
                "name": block["name"],
                "label": block["label"],
                "source_text": normalized_visible_text(block["review_text"]),
                "result": "pending",
                "original_excerpt": normalized_visible_text(block["review_text"])[:160],
                "plain_paraphrase": "",
                "who_when_what": "",
                "possible_confusion": "",
                "resolution": "",
            }
            for block in reader_review_block_sources(note_text)
        ],
        "unresolved_issues": [],
    }
    write_json(review_path, payload)
    audit["reader_review_required"] = True
    write_json(audit_path, audit)
    readiness_path = process_dir / REPORT_NAME
    if readiness_path.exists():
        readiness_path.unlink()
    return {
        "ok": True,
        "status": "READER_REVIEW_DRAFT_CREATED",
        "review": str(review_path),
        "review_input": str(reader_input_path),
        "allowed_inputs": [str(reader_input_path)],
        "reviewer_prompt": (
            f"只读取 {reader_input_path}，逐块用自己的话复述并报告疑问；"
            "不要读取正式目录、公开R、数据、探索记录或作者审阅。"
            "不同区块必须分别写出实际对象、时期、内容和疑点，不能复制同一套"
            "复述；发现同一原题、说明或处理重复呈现时必须退回修改。"
        ),
        "block_count": len(payload["blocks"]),
    }


def validate_reader_review(
    formal_dir: Path,
    process_dir: Path,
    topic_id: str,
    note_artifact: dict,
    author_reviewer: str,
) -> dict:
    review_path = process_dir / READER_REVIEW_NAME
    if not review_path.is_file():
        fail(f"{READER_REVIEW_NAME} does not exist; ordinary-reader review is required")
    with review_path.open("r", encoding="utf-8-sig") as handle:
        review = json.load(handle)
    reader_schema = review.get("schema_version")
    legacy_reader = reader_schema == LEGACY_READER_REVIEW_SCHEMA_VERSION
    if reader_schema not in {
        LEGACY_READER_REVIEW_SCHEMA_VERSION,
        READER_REVIEW_SCHEMA_VERSION,
    }:
        fail(
            "reader review schema_version must be "
            f"{LEGACY_READER_REVIEW_SCHEMA_VERSION} or {READER_REVIEW_SCHEMA_VERSION}"
        )
    expected_topic = topic_id.zfill(3)
    if str(review.get("topic_id", "")).zfill(3) != expected_topic:
        fail(f"reader review topic_id must be {expected_topic}")
    if review.get("status") != READER_REVIEW_PASS_STATUS:
        fail(f"reader review status must be {READER_REVIEW_PASS_STATUS}")
    reviewed_at = validate_iso_datetime(review.get("reviewed_at"))
    reviewer = nonempty_text(review.get("reviewer"), "reader reviewer", 3 if legacy_reader else 1)
    if reviewer.casefold() == author_reviewer.casefold():
        fail("ordinary-reader reviewer must differ from the author reviewer")
    confirmation = nonempty_text(
        review.get("reader_only_confirmation"),
        "reader_only_confirmation",
        30 if legacy_reader else 1,
    )
    if review.get("note") != note_artifact:
        fail("reader review is stale because the final note changed")

    note_path = formal_dir / note_artifact["path"]
    note_text = note_path.read_text(encoding="utf-8-sig")
    visible_note = normalized_visible_text(note_text)
    block_sources = reader_review_block_sources(
        note_text,
        include_materials=(reader_schema == LEGACY_READER_REVIEW_SCHEMA_VERSION),
    )
    expected_blocks = [
        {"name": block["name"], "label": block["label"]}
        for block in block_sources
    ]
    source_by_name = {
        block["name"]: normalized_visible_text(block["review_text"])
        for block in block_sources
    }
    expected_names = [item["name"] for item in expected_blocks]
    blocks = review.get("blocks")
    if not isinstance(blocks, list):
        fail("reader review blocks must be a list")
    names = [item.get("name") for item in blocks if isinstance(item, dict)]
    if names != expected_names:
        fail(
            "reader review blocks must match the final visible note in order; "
            f"expected={expected_names}, actual={names}"
        )
    paraphrase_owners: dict[str, str] = {}
    subject_owners: dict[str, str] = {}
    for block in blocks:
        name = block["name"]
        if block.get("result") != "pass":
            fail(f"reader review block {name} result must be pass")
        excerpt = nonempty_text(
            block.get("original_excerpt"), f"{name}.original_excerpt", 8 if legacy_reader else 1
        )
        normalized_excerpt = normalized_visible_text(excerpt)
        if normalized_excerpt not in visible_note:
            fail(f"reader review block {name} excerpt is not in the final note")
        if normalized_excerpt not in source_by_name[name]:
            fail(f"reader review block {name} excerpt comes from a different block")
        paraphrase = nonempty_text(
            block.get("plain_paraphrase"), f"{name}.plain_paraphrase", 20 if legacy_reader else 1
        )
        normalized_paraphrase = normalized_visible_text(paraphrase)
        if normalized_paraphrase == normalized_visible_text(excerpt):
            fail(f"reader review block {name} paraphrase cannot copy the excerpt")
        if normalized_paraphrase in paraphrase_owners:
            fail(
                f"reader review blocks {paraphrase_owners[normalized_paraphrase]} "
                f"and {name} reuse the same paraphrase"
            )
        paraphrase_owners[normalized_paraphrase] = name
        subject = nonempty_text(
            block.get("who_when_what"), f"{name}.who_when_what", 16 if legacy_reader else 1
        )
        normalized_subject = normalized_visible_text(subject)
        if normalized_subject in subject_owners:
            fail(
                f"reader review blocks {subject_owners[normalized_subject]} and "
                f"{name} reuse the same who-when-what description"
            )
        subject_owners[normalized_subject] = name
        nonempty_text(
            block.get("possible_confusion"), f"{name}.possible_confusion", 12 if legacy_reader else 1
        )
        nonempty_text(block.get("resolution"), f"{name}.resolution", 12 if legacy_reader else 1)
    unresolved = review.get("unresolved_issues")
    if not isinstance(unresolved, list):
        fail("reader review unresolved_issues must be a list")
    if unresolved:
        fail("reader review unresolved_issues must be empty before publication")
    return {
        "path": READER_REVIEW_NAME,
        "sha256": sha256_file(review_path),
        "reviewed_at": reviewed_at,
        "reviewer": reviewer,
        "confirmation": confirmation,
        "block_count": len(blocks),
    }


def initialize_audit(
    formal_dir: Path,
    process_dir: Path,
    topic_id: str,
    artifact_paths: dict[str, str],
    overwrite: bool = False,
    preserve_reader: bool = False,
) -> dict:
    formal_dir = formal_dir.resolve()
    process_dir = process_dir.resolve()
    if not formal_dir.is_dir():
        fail(f"formal directory does not exist: {formal_dir}")
    process_dir.mkdir(parents=True, exist_ok=True)
    audit_path = process_dir / AUDIT_NAME
    if audit_path.exists() and not overwrite:
        fail(f"{AUDIT_NAME} already exists; use --overwrite after a new regeneration")
    previous_audit = json.loads(audit_path.read_text(encoding="utf-8-sig")) if audit_path.exists() else {}
    reader_required = bool(previous_audit.get("reader_review_required")) or (
        process_dir / READER_REVIEW_NAME
    ).exists()

    change_impact = validate_impact(formal_dir, process_dir, topic_id)

    artifacts = {
        role: relative_artifact(formal_dir, artifact_paths[role], role)
        for role in REQUIRED_ARTIFACTS
    }
    validate_result_check(formal_dir, process_dir, artifacts)
    questionnaire_rendering = validate_questionnaire_rendering(
        formal_dir,
        process_dir,
        artifacts["note"]["path"],
    )
    if preserve_reader:
        if not audit_path.is_file():
            fail("preserving a reader review requires an existing author audit")
        previous = json.loads(audit_path.read_text(encoding="utf-8-sig"))
        if previous.get("status") != (ARTIFACT_STATUS if previous.get("schema_version") == 7 else PASS_STATUS):
            fail("preserving a reader review requires a passed author audit")
        validate_reader_review(
            formal_dir, process_dir, topic_id, artifacts["note"],
            previous.get("reviewer", ""),
        )
    payload = {
        "schema_version": AUDIT_SCHEMA_VERSION,
        "review_policy": REVIEW_POLICY,
        "reader_review_required": reader_required,
        "topic_id": topic_id.zfill(3),
        "status": ARTIFACT_STATUS,
        "artifacts": artifacts,
        "change_impact": {
            "path": change_impact["path"],
            "sha256": change_impact["sha256"],
        },
        "reader_copy": change_impact["reader_copy"],
        "questionnaire_rendering": questionnaire_rendering,
        "unresolved_issues": previous_audit.get("unresolved_issues", []),
    }
    write_json(audit_path, payload)
    reader_review_path = process_dir / READER_REVIEW_NAME
    if reader_review_path.exists() and not preserve_reader:
        reader_review_path.unlink()
    reader_input_path = process_dir / READER_INPUT_NAME
    if reader_input_path.exists() and not preserve_reader:
        reader_input_path.unlink()
    readiness_path = process_dir / REPORT_NAME
    if readiness_path.exists():
        readiness_path.unlink()
    return {
        "ok": True,
        "status": "ARTIFACTS_BOUND",
        "audit": str(audit_path),
        "artifacts": artifacts,
        "change_impact": change_impact,
        "questionnaire_rendering": questionnaire_rendering,
        "reader_review_preserved": preserve_reader,
    }


def nonempty_text(value: object, field: str, minimum: int = 1) -> str:
    if not isinstance(value, str) or len(value.strip()) < minimum:
        fail(f"{field} must contain at least {minimum} characters")
    return value.strip()


def validate_iso_datetime(value: object) -> str:
    text = nonempty_text(value, "audited_at")
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        fail(f"audited_at must be ISO 8601: {error}")
    return text


def publication_stage_review(process_dir: Path, input_path: Path, role: str) -> dict | None:
    """Validate a registered review without inventing one for existing work."""
    from execution_report import REPORT_NAME as EXECUTION_REPORT_NAME, validate_stage_review

    path = process_dir / EXECUTION_REPORT_NAME
    if not path.is_file():
        return None
    report = json.loads(path.read_text(encoding="utf-8-sig"))
    if role not in report.get("stage_reviews", {}):
        return None
    review = report["stage_reviews"][role]
    if (review.get("mode") != "independent" or not review.get("review_output")
            or not report.get("primary_agent_id") or not review.get("agent_id")
            or review["agent_id"] == report["primary_agent_id"]):
        fail(role + "需要独立代理和实际交付")
    validate_stage_review(report, role, [input_path])
    return {"role": role, "record": review}


def publication_supplementary_review(process_dir: Path, note_path: Path) -> dict | None:
    return publication_stage_review(process_dir, note_path, "成品补充审核")


def publication_copy_review(process_dir: Path, formal_dir: Path) -> dict | None:
    return publication_stage_review(process_dir, formal_dir / "文案.md", "文案内容审核")


def validate_audit(
    formal_dir: Path,
    process_dir: Path,
    topic_id: str,
    report_path: Path | None = None,
    write_report: bool = True,
    order_only: bool = False,
    summary_only: bool = False,
    metadata_only: bool = False,
    component_only: bool = False,
) -> dict:
    formal_dir = formal_dir.resolve()
    process_dir = process_dir.resolve()
    if order_only or summary_only or metadata_only or component_only:
        if sum((order_only, summary_only, metadata_only, component_only)) != 1:
            fail('Choose one scoped update')
        if component_only:
            from component_display import verify
        elif metadata_only:
            from legacy_delivery_checks import verify_metadata_update as verify
        elif summary_only:
            from definition_summary import verify
        else:
            from definition_order import verify
        result = verify(formal_dir, process_dir, topic_id)
        result["supplementary_review"] = publication_supplementary_review(
            process_dir, formal_dir / result["artifacts"]["note"]["path"]
        )
        result["copy_content_review"] = publication_copy_review(process_dir, formal_dir)
        result.update(status='PUBLISH_READY', checked_at=datetime.now(timezone.utc).isoformat())
        if write_report:
            write_json(report_path or process_dir / REPORT_NAME, result)
        return result
    audit_path = process_dir / AUDIT_NAME
    with audit_path.open("r", encoding="utf-8-sig") as handle:
        audit = json.load(handle)

    expected_topic = topic_id.zfill(3)
    if audit.get("schema_version") not in (5, 6, AUDIT_SCHEMA_VERSION):
        fail(
            f"readability audit schema_version must be {AUDIT_SCHEMA_VERSION}; "
            "initialize a new audit for the current workflow"
        )
    if str(audit.get("topic_id", "")).zfill(3) != expected_topic:
        fail(f"readability audit topic_id must be {expected_topic}")
    mechanical = audit.get("schema_version") == 7
    if mechanical:
        if audit.get("status") != ARTIFACT_STATUS:
            fail(f"artifact binding status must be {ARTIFACT_STATUS}")
        reviewer = ""
        review_record = {"validation_basis": "mechanical_checks_only", "writing_quality": "NOT_ASSESSED"}
    else:
        if audit.get("status") != PASS_STATUS:
            fail(f"readability audit status must be {PASS_STATUS}")
        reviewer = nonempty_text(audit.get("reviewer"), "reviewer", 3)
        if audit.get("schema_version") == 5:
            # Preserve the original claims in historical records; do not upgrade them.
            review_record = {
                "audited_at": validate_iso_datetime(audit.get("audited_at")),
                "full_read_confirmation": nonempty_text(
                    audit.get("full_read_confirmation"), "full_read_confirmation", 20
                ),
            }
        else:
            if "audited_at" in audit or "full_read_confirmation" in audit:
                fail("new audits use review_scope; checked_at is recorded by the checker")
            review_record = {"review_scope": nonempty_text(audit.get("review_scope"), "review_scope")}
    current_impact = validate_impact(formal_dir, process_dir, expected_topic)
    recorded_impact = audit.get("change_impact")
    if not isinstance(recorded_impact, dict):
        fail("readability audit change_impact is missing")
    if recorded_impact.get("path") != current_impact["path"]:
        fail("readability audit change_impact path differs from the current checklist")
    if str(recorded_impact.get("sha256", "")).upper() != current_impact["sha256"]:
        fail(
            "readability audit is stale because definition_change_impact.json changed"
        )
    recorded_copy = audit.get("reader_copy")
    if not isinstance(recorded_copy, dict):
        fail("readability audit reader_copy is missing")
    if recorded_copy.get("path") != current_impact["reader_copy"]["path"]:
        fail("readability audit reader_copy path differs from the current copy")
    if str(recorded_copy.get("sha256", "")).upper() != current_impact[
        "reader_copy"
    ]["sha256"]:
        fail(
            f"readability audit is stale because {READER_COPY_NAME} changed"
        )

    artifacts = audit.get("artifacts")
    if not isinstance(artifacts, dict):
        fail("artifacts must be an object")
    current_hashes: dict[str, dict] = {}
    for role in REQUIRED_ARTIFACTS:
        item = artifacts.get(role)
        if not isinstance(item, dict):
            fail(f"artifacts.{role} is missing")
        relative = nonempty_text(item.get("path"), f"artifacts.{role}.path")
        expected_hash = nonempty_text(
            item.get("sha256"), f"artifacts.{role}.sha256", 64
        ).upper()
        path = (formal_dir / relative).resolve()
        try:
            path.relative_to(formal_dir)
        except ValueError:
            fail(f"artifacts.{role}.path leaves the formal directory")
        if not path.is_file():
            fail(f"audited artifact is missing: {path}")
        current_hash = sha256_file(path)
        if current_hash != expected_hash:
            fail(
                f"readability audit is stale because {role} changed; "
                "initialize the current artifact binding again"
            )
        current_hashes[role] = {"path": relative, "sha256": current_hash}

    questionnaire_rendering = validate_questionnaire_rendering(
        formal_dir,
        process_dir,
        current_hashes["note"]["path"],
    )
    content_consistency = validate_note(
        formal_dir / READER_COPY_NAME,
        formal_dir / current_hashes["note"]["path"],
        formal_dir / current_hashes["analysis_codebook"]["path"],
        record=json.loads((process_dir / SOURCE_RECORD_NAME).read_text(encoding="utf-8-sig")),
    )
    if audit.get("questionnaire_rendering") != questionnaire_rendering:
        fail(
            "readability audit is stale because questionnaire evidence or its "
            "final rendering changed"
        )

    scopes = []
    finding_count = 0
    if not mechanical:
        scopes = audit.get("scopes")
        if not isinstance(scopes, list):
            fail("scopes must be a list")
        scope_names = [item.get("name") for item in scopes if isinstance(item, dict)]
        required_names = [name for name, _ in REQUIRED_SCOPES]
        if len(scope_names) != len(set(scope_names)):
            fail("scopes contain duplicate names")
        if set(scope_names) != set(required_names):
            missing = sorted(set(required_names) - set(scope_names))
            unexpected = sorted(set(scope_names) - set(required_names))
            fail(f"readability scopes mismatch; missing={missing}, unexpected={unexpected}")

        finding_count = 0
        scope_evidence_owners: dict[str, str] = {}
        for item in scopes:
            if not isinstance(item, dict):
                fail("every readability scope must be an object")
            name = item["name"]
            if item.get("result") != "pass":
                fail(f"scope {name} result must be pass")
            evidence_text = nonempty_text(
                item.get("evidence"), f"scope {name} evidence", 20
            )
            normalized_evidence = normalized_visible_text(evidence_text)
            if normalized_evidence in scope_evidence_owners:
                fail(
                    f"readability scopes {scope_evidence_owners[normalized_evidence]} "
                    f"and {name} reuse the same evidence"
                )
            scope_evidence_owners[normalized_evidence] = name
            findings = item.get("findings")
            if not isinstance(findings, list):
                fail(f"scope {name} findings must be a list")
            for index, finding in enumerate(findings, start=1):
                if not isinstance(finding, dict):
                    fail(f"scope {name} finding {index} must be an object")
                nonempty_text(finding.get("location"), f"{name} finding {index} location")
                nonempty_text(finding.get("problem"), f"{name} finding {index} problem")
                nonempty_text(
                    finding.get("resolution"), f"{name} finding {index} resolution"
                )
                finding_count += 1

            if (
                name == "public_r_comments"
                and "public_r" in current_impact["changed_dimensions"]
            ):
                walkthrough = item.get("code_walkthrough")
                if not isinstance(walkthrough, list) or not walkthrough:
                    fail(
                        "public R code walkthrough is required when public_r changed; "
                        "comments-only review cannot pass"
                    )
                for index, block in enumerate(walkthrough, start=1):
                    if not isinstance(block, dict):
                        fail(f"public R code walkthrough block {index} must be an object")
                    for field in (
                        "location",
                        "input",
                        "action",
                        "output",
                        "plain_paraphrase",
                    ):
                        nonempty_text(
                            block.get(field),
                            f"public R code walkthrough block {index} {field}",
                            5,
                        )
                    if block.get("result") != "pass":
                        fail(
                            f"public R code walkthrough block {index} result must be pass"
                        )


    unresolved = audit.get("unresolved_issues")
    if not isinstance(unresolved, list):
        fail("unresolved_issues must be a list")
    if unresolved:
        fail("unresolved_issues must be empty before publication")

    reader_review = publication_reader_review(
        audit, formal_dir, process_dir, expected_topic, current_hashes["note"], reviewer
    )

    result_check = validate_result_check(formal_dir, process_dir, current_hashes)
    result = {
        "ok": True,
        "status": "PUBLISH_READY",
        "result_check": result_check,
        "topic_id": expected_topic,
        "reviewer": reviewer,
        **review_record,
        "scope_count": len(scopes),
        "finding_count": finding_count,
        "audit": str(audit_path),
        "audit_sha256": sha256_file(audit_path),
        "artifacts": current_hashes,
        "change_impact": current_impact,
        "questionnaire_rendering": questionnaire_rendering,
        "reader_review": reader_review,
        "supplementary_review": publication_supplementary_review(
            process_dir, formal_dir / current_hashes["note"]["path"]
        ),
        "copy_content_review": publication_copy_review(process_dir, formal_dir),
        "content_consistency": content_consistency,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    if write_report:
        if report_path is None:
            report_path = process_dir / REPORT_NAME
        else:
            report_path = report_path.resolve()
        write_json(report_path, result)
        result["report"] = str(report_path)
    return result


def publication_reader_review(audit, formal_dir, process_dir, topic_id, note, reviewer):
    # Existing reviews remain binding; omitting a new review is not a pass verdict.
    if (audit.get("review_policy") == REVIEW_POLICY
            and not audit.get("reader_review_required", False)
            and not (process_dir / READER_REVIEW_NAME).exists()):
        return {"status": "NOT_REQUESTED", "required": False}
    return validate_reader_review(formal_dir, process_dir, topic_id, note, reviewer)


def verify_existing_readiness(
    formal_dir: Path,
    process_dir: Path,
    topic_id: str,
    without_data_attachment: bool = False,
    order_only: bool = False,
    summary_only: bool = False,
    metadata_only: bool = False,
    component_only: bool = False,
) -> dict:
    process_dir = process_dir.resolve()
    report_path = process_dir / REPORT_NAME
    if not report_path.is_file():
        fail(
            f"{REPORT_NAME} does not exist; publication cannot begin without a "
            "current PUBLISH_READY report"
        )
    with report_path.open("r", encoding="utf-8-sig") as handle:
        recorded = json.load(handle)
    current = validate_audit(
        formal_dir,
        process_dir,
        topic_id,
        write_report=False,
        order_only=order_only,
        summary_only=summary_only,
        metadata_only=metadata_only,
        component_only=component_only,
    )
    if recorded.get("status") != "PUBLISH_READY":
        fail("publish readiness status must be PUBLISH_READY")
    comparisons = (
        ("scope", recorded.get("scope"), current.get("scope")),
        ("topic_id", recorded.get("topic_id"), current.get("topic_id")),
        ("audit_sha256", recorded.get("audit_sha256"), current.get("audit_sha256")),
        ("artifacts", recorded.get("artifacts"), current.get("artifacts")),
        ("result_check", recorded.get("result_check"), current.get("result_check")),
        (
            "change_impact",
            recorded.get("change_impact"),
            current.get("change_impact"),
        ),
        (
            "reader_review",
            recorded.get("reader_review"),
            current.get("reader_review"),
        ),
        ("supplementary_review", recorded.get("supplementary_review"), current.get("supplementary_review")),
        ("copy_content_review", recorded.get("copy_content_review"), current.get("copy_content_review")),
        (
            "questionnaire_rendering",
            recorded.get("questionnaire_rendering"),
            current.get("questionnaire_rendering"),
        ),
    )
    for label, old_value, current_value in comparisons:
        if old_value != current_value:
            fail(
                f"{REPORT_NAME} is stale because {label} differs from the "
                "current reviewed version"
            )
    note_path = (formal_dir / current["artifacts"]["note"]["path"]).resolve()
    note_text = note_path.read_text(encoding="utf-8-sig")
    upload = {
        "note": str(note_path),
        "body_check": {
            "newline": "LF",
            "length_utf16": len(note_text.encode("utf-16-le")) // 2,
            "head": note_text[:160],
            "tail": note_text[-150:],
        },
        "attachments": [
            {"role": role, "path": str((formal_dir / current["artifacts"][role]["path"]).resolve())}
            for role in (("analysis_codebook",) if without_data_attachment else ("analysis_db", "analysis_codebook"))
        ],
        "omitted_attachment_roles": ["analysis_db"] if without_data_attachment else [],
        "attachment_location": "侧栏文档",
    }
    previous_sync = process_dir / "website_sync_result.json"
    if previous_sync.is_file():
        previous = json.loads(previous_sync.read_text(encoding="utf-8-sig"))
        if previous.get("ok") is True and previous.get("status") in ("ARTICLE_PAGE_RETURNED", "ARTICLE_SAVED_CONFIRMED"):
            upload["previous_sync"] = previous
    return {
        "ok": True,
        "status": "PUBLISH_READY_VERIFIED",
        "topic_id": current["topic_id"],
        "report": str(report_path),
        "report_sha256": sha256_file(report_path),
        "artifacts": current["artifacts"],
        "change_impact": current["change_impact"],
        "questionnaire_rendering": current["questionnaire_rendering"],
        "reader_review": current["reader_review"],
        "supplementary_review": current.get("supplementary_review"),
        "copy_content_review": current.get("copy_content_review"),
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "upload": upload,
    }


def build_cua_sync_action(
    upload: dict,
    base_url: str,
    post_id: str,
    database: str,
    topic_id: str,
    topic_name: str,
    website_title: str | None = None,
    sync_started_at: str | None = None,
    include_preload: bool = True,
    create: bool = False,
    directory_tag: str | None = None,
    sync_run_id: str | None = None,
    sync_attempt: int | None = None,
    cross_database_topic: str | None = None,
    taxonomy_plan: dict | None = None,
    edit_id: str | None = None,
    language: str | None = None,
    dataset_id: str | None = None,
    website_prepare: dict | None = None,
) -> dict:
    navigation = upload.get('navigation_removal')
    if navigation:
        from definition_display import remove_source_navigation
        before = Path(navigation['before'])
        if sha256_file(before) != navigation['before_sha256']:
            fail('来源导航删除的原文基线已变化')
        old = before.read_text(encoding='utf-8-sig')
        expected, count = remove_source_navigation(old)
        if not count or expected != Path(upload['note']).read_text(encoding='utf-8-sig'):
            fail('来源导航删除之外的正文发生变化')
        if create or upload['attachments'] or taxonomy_plan or directory_tag or cross_database_topic:
            fail('导航删除不能新建文章、替换附件或修改栏目')
        if not isinstance(navigation.get('attachment_names'), list) or not all(isinstance(n, str) and n for n in navigation['attachment_names']):
            fail('导航删除缺少原附件列表')
    base_url = base_url.strip().rstrip("/")
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        fail("--base-url must be an absolute http or https URL")
    post_id = (post_id or "").strip()
    if create and post_id:
        fail("--create cannot be combined with --post-id")
    if edit_id is not None:
        if create:
            fail("--create cannot be combined with --edit-id")
        if not re.fullmatch(r"[1-9][0-9]*", edit_id):
            fail("--edit-id must be the observed positive integer editor ID")
    plans = dict(taxonomy_plan or {})
    for field, value in (("directory_tag", directory_tag), ("cross_database_topic", cross_database_topic)):
        if value:
            if field in plans and plans[field].get("value") != value.strip():
                fail(f"Conflicting taxonomy values: {field}")
            plans.setdefault(field, {"value": value.strip(), "mode": "existing"})
    if create and "cross_database_topic" not in plans:
        plans["cross_database_topic"] = {"value": topic_name, "mode": "existing"}
    for field, spec in plans.items():
        if field not in {"directory_tag", "cross_database_topic"} or not isinstance(spec, dict):
            fail("Invalid taxonomy plan field")
        if not isinstance(spec.get("value"), str) or not spec["value"].strip() or spec.get("mode") not in {"existing", "create"}:
            fail(f"Taxonomy plan requires value and existing/create mode: {field}")
        spec["value"] = spec["value"].strip()
        if spec["mode"] == "create" and (
            not isinstance(spec.get("options"), list) or
            not all(isinstance(item, str) and item.strip() for item in spec["options"]) or
            not isinstance(spec.get("reason"), str) or not spec["reason"].strip()
        ):
            fail(f"New taxonomy value requires reviewed options and reason: {field}")
    if create and not (website_title and "directory_tag" in plans):
        fail("--create requires --website-title and --directory-tag")
    if not create and not re.fullmatch(r"(?:local-)?[1-9][0-9]*", post_id):
        fail("--post-id must be a positive integer or local- followed by a positive integer")

    attachments = [
        {"role": item["role"], "path": item["path"], "name": Path(item["path"]).name,
         "sha256": sha256_file(Path(item["path"]))}
        for item in upload["attachments"]
    ]
    database_label = {"nhanesiii": "NHANES III"}.get(database.casefold(), database)
    expected_title_parts = [database_label, topic_name]
    database_category = database_label
    if database.casefold() == "nhis":
        from nhis_export_contract import publication_category
        database_category = publication_category(dataset_id)
    if database.casefold() == "klosa":
        if language not in {"en", "ko"}:
            fail("KLoSA publication requires verified source language en or ko")
        database_category = {"en": "KLoSA（英文）", "ko": "KLoSA（韩文）"}[language]
    identity_title = None
    if website_prepare is not None:
        if create:
            fail("--website-prepare is only supported for existing articles")
        if not isinstance(website_prepare, dict):
            fail("Invalid website preparation result")
        page = website_prepare
        prepared_edit = str(page.get("edit_id") or "")
        if (page.get("ok") is not True or page.get("status") != "WEBSITE_EDITOR_READY"
            or page.get("authenticated") is not True or page.get("create") is not False
            or str(page.get("post_id")) != post_id
            or not re.fullmatch(r"[1-9][0-9]*", prepared_edit)
            or (edit_id is not None and edit_id != prepared_edit)
            or page.get("url") != f"{base_url}/nodes/edit/{prepared_edit}/"
            or not isinstance(page.get("category"), str)
            or page["category"].strip().casefold() != database_category.casefold()
            or not isinstance(page.get("title"), str) or not page["title"].strip()
            or database_label.casefold() not in page["title"].casefold()):
            fail("Website preparation does not match the site, post, editor, database or authenticated identity")
        edit_id = prepared_edit
        identity_title = page["title"]
        expected_title_parts = [database_label]
    explicit_title = bool(website_title)
    website_title = website_title.strip() if website_title else (identity_title or f"{database.upper()} {topic_name}")
    # Topic numbers belong to local organization, not the published title.
    if str(topic_id).isdigit() and (identity_title is None or explicit_title):
        website_title = re.sub(
            rf"^0*{re.escape(str(int(topic_id)))}[\s_—–.、:：-]+", "", website_title
        ).strip()
    if website_title:
        folded_title = website_title.casefold()
        missing_parts = [
            part for part in expected_title_parts if part.casefold() not in folded_title
        ]
        if missing_parts:
            fail(
                "--website-title must contain the database and topic name; "
                f"missing: {', '.join(missing_parts)}"
            )
    payload = {
        "create": create,
        "database": database,
        "database_category": database_category,
        "directory_tag": directory_tag.strip() if directory_tag else None,
        "taxonomy_plan": plans,
        "post_id": post_id,
        "post_url": None if create else f"{base_url}/nodes/post/{post_id}/",
        "post_url_prefix": f"{base_url}/nodes/post/",
        "edit_url": f"{base_url}/nodes/edit/" if create else f"{base_url}/nodes/edit/{edit_id or post_id.removeprefix('local-')}/",
        "success_url_pattern": "**/nodes/post/*/",
        "identity_title_parts": [identity_title] if identity_title else expected_title_parts,
        "identity_title_exact": identity_title,
        "identity_category": website_prepare["category"] if identity_title else None,
        "expected_title_parts": [website_title] if identity_title else expected_title_parts,
        "desired_title": website_title,
        "note": upload["note"],
        "note_sha256": sha256_file(Path(upload["note"])),
        "body_check": upload["body_check"],
        "attachments": attachments,
        "previous_sync": upload.get("previous_sync", {}),
        "sync_started_at": sync_started_at,
        "sync_run_id": sync_run_id,
        "sync_attempt": sync_attempt,
        "dispatch_limit_ms": 60000,
    }
    if navigation:
        payload['navigation_removal'] = dict(navigation, previous_body_sha256=hashlib.sha256(old.encode('utf-8')).hexdigest())
    if upload.get('component_preserve'):
        payload['component_preserve'] = upload['component_preserve']
    existing_tab_match = [url for url in (payload["post_url"], payload["edit_url"]) if url]
    existing_tab_match_json = json.dumps(existing_tab_match, ensure_ascii=False)
    helper_script = rf'''function validDbCodeBookPostUrl(postUrl, payload) {{
  const prefix = payload.post_url_prefix;
  if (!postUrl.startsWith(prefix) || !/^(?:local-)?[1-9][0-9]*\/$/.test(postUrl.slice(prefix.length))) return false;
  if (payload.create) return true;
  const identity = url => url.slice(prefix.length).replace(/^local-/, "");
  return payload.post_url.startsWith(prefix) && identity(postUrl) === identity(payload.post_url);
}}
async function resolveDbCodeBookTab(expectedUrls) {{
  if (typeof dbCodeBookBrowser === "undefined" || !dbCodeBookBrowser?.tabs) {{
    throw new Error("请先按浏览器技能连接选定的 Chrome 或 Edge，并绑定 dbCodeBookBrowser");
  }}
  const browser = dbCodeBookBrowser;
  const normalize = async value => {{
    try {{
      const url = typeof dbCodeBookParseUrl === "function"
        ? await dbCodeBookParseUrl(value) : new URL(value);
      url.hash = "";
      return url.href.replace(/\/$/, "");
    }} catch {{ return null; }}
  }};
  const expected = new Set(await Promise.all(expectedUrls.map(normalize)));
  const selected = await browser.tabs.selected();
  if (selected && expected.has(await normalize(await selected.url()))) return selected;
  const tabs = await browser.tabs.list();
  const matches = [];
  for (const item of tabs) if (expected.has(await normalize(item.url))) matches.push(item);
  if (matches.length !== 1) {{
    throw new Error(`未找到唯一匹配的网站标签页，当前找到 ${{matches.length}} 个`);
  }}
  return browser.tabs.get(matches[0].id);
}}
async function chooseVisibleFile(tab, selector, filePath) {{
  const chooserPromise = tab.playwright.waitForEvent("filechooser");
  await tab.playwright.locator(selector).click();
  const chooser = await chooserPromise;
  await chooser.setFiles([filePath]);
}}
async function verifyPreparedIdentity(tab, payload) {{
  if (!payload.identity_title_exact) return;
  if (await tab.url() !== payload.edit_url) throw new Error("已准备的编辑页已改变");
  await tab.playwright.locator("#title").waitFor({{state:"visible"}});
  const state = await tab.playwright.evaluate(() => ({{
    title: document.querySelector('#title')?.value,
    category: document.querySelector('#category')?.value,
    editor: !!document.querySelector('#editor'),
    button: document.querySelector('.btn-publish')?.textContent.trim()
  }}));
  if (state.title !== payload.identity_title_exact || state.category !== payload.identity_category ||
      !state.editor || state.button !== '更新文章')
    throw new Error("已准备的文章标题、数据库或编辑控件已变化");
}}
async function syncDbCodeBookPost(tab, payload, checkpoint = null) {{
  const phase = checkpoint?.phase;
  if (typeof dbCodeBookOperationReceipt !== 'undefined') {{
    dbCodeBookOperationReceipt.submission_requested = false;
  }}
  const startedAt = checkpoint?.startedAt || Date.now();
  const syncStartedAt = payload.sync_started_at
    ? Date.parse(payload.sync_started_at)
    : null;
  if (payload.sync_started_at && Number.isNaN(syncStartedAt)) {{
    throw new Error("网站同步开始时间无效；未操作网站");
  }}
  const dispatchLatencyMs = syncStartedAt === null
    ? null
    : startedAt - syncStartedAt;
  if (dispatchLatencyMs !== null &&
      dispatchLatencyMs > payload.dispatch_limit_ms) {{
    throw new Error(
      `网站同步启动后 ${{dispatchLatencyMs}} 毫秒仍未执行固定程序；未操作网站`
    );
  }}
  const timings = checkpoint?.timings || {{}};
  let taxonomy = checkpoint?.taxonomy || {{}};
  let submissionStarted = false;
  try {{
    let stepStarted = Date.now();
    let keep = checkpoint?.keep || 0;
    if (phase && phase !== "prepare" && await tab.url() !== payload.edit_url) {{
      throw new Error("上传过程中编辑页已改变，停止提交");
    }}
    if (!phase || phase === "prepare") {{
    if (payload.identity_title_exact) await verifyPreparedIdentity(tab, payload);
    else if (await tab.url() !== payload.edit_url) await tab.goto(payload.edit_url);
    const currentUrl = await tab.playwright.evaluate(() => location.href);
    if (currentUrl !== payload.edit_url) {{
      throw new Error(`未进入指定编辑页：${{currentUrl}}`);
    }}
    timings.open_edit_ms = Date.now() - stepStarted;

    stepStarted = Date.now();
    const title = tab.playwright.locator("#title");
    await title.waitFor({{ state: "visible" }});
    let titleValue = "";
    const titleDeadline = Date.now() + 5000;
    while (!payload.create && Date.now() < titleDeadline) {{
      titleValue = await title.evaluate(el => el.value);
      if (payload.identity_title_parts.every(
        part => titleValue.toLocaleLowerCase().includes(String(part).toLocaleLowerCase())
      )) break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }}
    if (payload.create) {{
      const blank = await tab.playwright.evaluate(() => ({{
        title: document.querySelector("#title").value,
        body: document.querySelector("#editor").value,
        attachments: document.querySelector("#documents-sidebar-list").innerText.trim()
      }}));
      if (blank.title || blank.body || blank.attachments) {{
        throw new Error("新建表单不是空白；未覆盖现有草稿");
      }}
    }}
    for (const part of payload.create ? [] : payload.identity_title_parts) {{
      if (!titleValue.toLocaleLowerCase().includes(String(part).toLocaleLowerCase())) {{
        throw new Error(`文章身份不符，标题缺少：${{part}}`);
      }}
    }}
    if (payload.component_preserve) {{
      const current = await tab.playwright.evaluate(() => ({{
        category: document.querySelector('#category').value,
        attachments: document.querySelector('#documents-sidebar-list').innerText.split(/\r?\n/)
          .map(line => line.trim()).filter(line => /\.(xlsx|xls|csv|docx?|txt|pdf)$/i.test(line))
      }}));
      const currentTaxonomy = await readWebsiteTaxonomy(tab);
      if (titleValue !== payload.component_preserve.title || current.category !== payload.component_preserve.category ||
          JSON.stringify(current.attachments) !== JSON.stringify(payload.component_preserve.attachment_names) ||
          Object.entries(payload.component_preserve.fields).some(([key, value]) => currentTaxonomy[key].current !== value))
        throw new Error('组分更新前网站标题、分类、标签或附件已变化');
      const original = await tab.playwright.locator('#editor').evaluate(el => el.value.replace(/\r\n/g, '\n'));
      const signature = await tab.playwright.evaluate(async value => {{
        const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value));
        return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join('');
      }}, original);
      if (signature !== payload.component_preserve.previous_body_sha256)
        throw new Error('组分更新前网站正文与保留的旧稿不一致');
    }}
    timings.identity_check_ms = Date.now() - stepStarted;

    if (payload.navigation_removal) {{
      if (titleValue !== payload.desired_title) throw new Error("导航清理不能修改标题");
      const original = await tab.playwright.locator("#editor").evaluate(el => el.value.replace(/\r\n/g, "\n"));
      const signature = await tab.playwright.evaluate(async value => {{
        const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value));
        return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join('');
      }}, original);
      if (signature !== payload.navigation_removal.previous_body_sha256) throw new Error("待清理原正文已经变化");
    }}

    stepStarted = Date.now();
    if (payload.desired_title && titleValue !== payload.desired_title) {{
      await title.fill(payload.desired_title);
      titleValue = await title.evaluate(el => el.value);
      if (titleValue !== payload.desired_title) {{
        throw new Error("文章标题未更新为指定值");
      }}
    }}
    for (const part of payload.expected_title_parts) {{
      if (!titleValue.toLocaleLowerCase().includes(String(part).toLocaleLowerCase())) {{
        throw new Error(`最终标题缺少：${{part}}`);
      }}
    }}
    timings.title_update_ms = Date.now() - stepStarted;
    if (payload.create) {{
      const categoryOptions = await tab.playwright.evaluate(() => {{
        const groups = JSON.parse(document.querySelector("#note-dataset-groups")?.textContent || "[]");
        return Array.from(document.querySelector("#category").options, option => ({{
          label: option.textContent.trim(), value: option.value,
          group: groups.find(group => group.items.some(item => item.value === option.value))?.name || null
        }}));
      }});
      const matchingCategories = categoryOptions.filter(option =>
        option.label.toLocaleLowerCase() === payload.database_category.trim().toLocaleLowerCase()
      );
      if (matchingCategories.length !== 1) throw new Error("未找到唯一匹配的数据库选项");
      const categoryControl = tab.playwright.locator("#category");
      if (await categoryControl.isVisible()) {{
        await categoryControl.selectOption({{ value: matchingCategories[0].value }});
      }} else {{
        const trigger = tab.playwright.getByRole("button", {{name: "数据库", exact: true}});
        if (await trigger.getAttribute("aria-expanded") !== "true") await trigger.click();
        if (matchingCategories[0].group) {{
          await tab.playwright.getByRole("menuitem", {{name: matchingCategories[0].group, exact: true}}).click();
        }}
        await tab.playwright.getByRole("menuitem", {{name: matchingCategories[0].label, exact: true}}).click();
      }}
      const metadata = await tab.playwright.evaluate(() => ({{
        database: document.querySelector("#category").selectedOptions[0].textContent.trim()
      }}));
      if (metadata.database.toLocaleLowerCase() !== payload.database_category.trim().toLocaleLowerCase()) {{
        throw new Error("数据库未设置成功");
      }}
    }}
    if (Object.keys(payload.taxonomy_plan || {{}}).length) {{
      taxonomy = await applyWebsiteTaxonomy(tab, payload.taxonomy_plan);
    }}

    stepStarted = Date.now();
    const editor = tab.playwright.locator("#editor");
    if (!payload.create) await tab.playwright.getByRole("button", {{ name: "清空内容" }}).click();
    const emptyLength = await editor.evaluate(el => el.value.length);
    if (emptyLength !== 0) throw new Error("清空正文后编辑器仍非空");
    if (phase) return {{ok: true, phase: "body", startedAt, timings, taxonomy,
      uploadStartedAt: stepStarted}};
    await chooseVisibleFile(tab, "#content-import-input", payload.note);
    }}

    const editor = tab.playwright.locator("#editor");
    const body = await editor.evaluate(el => ({{
      length: el.value.length,
      head: el.value.slice(0, 160),
      tail: el.value.slice(-150)
    }}));
    if (body.length !== payload.body_check.length_utf16 ||
        body.head !== payload.body_check.head ||
        body.tail !== payload.body_check.tail) {{
      throw new Error("导入正文与发布入口核对值不一致");
    }}
    if (!phase || phase === "body") {{
    timings.body_import_ms = Date.now() - (checkpoint?.uploadStartedAt || stepStarted);

    stepStarted = Date.now();
    const sidebar = tab.playwright.locator("#documents-sidebar-list");
    const readAttachmentNames = text => text.split(/\r?\n/)
      .map(line => line.trim()).filter(line => /\.(xlsx|xls|csv|docx?|txt|pdf)$/i.test(line));
    const existingNames = readAttachmentNames(await sidebar.innerText());
    const previous = payload.previous_sync;
    keep = 0;
    if (payload.navigation_removal) {{
      if (JSON.stringify(existingNames) !== JSON.stringify(payload.navigation_removal.attachment_names))
        throw new Error("导航清理期间附件列表已变化");
      keep = existingNames.length;
    }}
    else if (payload.component_preserve) {{
      if (JSON.stringify(existingNames) !== JSON.stringify(payload.component_preserve.attachment_names))
        throw new Error('组分更新期间附件列表已变化');
      keep = existingNames.length;
    }}
    else if (!payload.create && previous.post_url === payload.post_url) {{
      const prior = previous.attachment_signatures || [];
      while (keep < payload.attachments.length && keep < existingNames.length) {{
        const expected = payload.attachments[keep];
        if (existingNames[keep] !== expected.name || prior[keep]?.name !== expected.name ||
            prior[keep]?.sha256 !== expected.sha256) break;
        keep++;
      }}
    }}
    let deleteButtons = sidebar.locator('button[title="删除"]');
    while (await deleteButtons.count() > keep) {{
      await deleteButtons.last().click();
      deleteButtons = sidebar.locator('button[title="删除"]');
    }}
    if (phase) return {{ok: true, phase: "submit", startedAt, timings, keep, taxonomy,
      uploadStartedAt: stepStarted}};
    for (const attachment of payload.attachments.slice(keep)) {{
      await chooseVisibleFile(tab, "#documents-sidebar-input", attachment.path);
    }}
    }}
    const sidebar = tab.playwright.locator("#documents-sidebar-list");
    const sidebarText = await sidebar.innerText();
    const actualNames = sidebarText.split(/\r?\n/)
      .map(line => line.trim())
      .filter(line => /\.(xlsx|xls|csv|docx?|txt|pdf)$/i.test(line));
    const expectedNames = payload.navigation_removal ? payload.navigation_removal.attachment_names : payload.attachments.map(item => item.name);
    if (JSON.stringify(actualNames) !== JSON.stringify(expectedNames)) {{
      throw new Error(`侧栏附件顺序不符：${{actualNames.join(", ")}}`);
    }}
    timings.attachments_ms = Date.now() - (checkpoint?.uploadStartedAt || stepStarted);

    const finalTitle = await tab.playwright.locator("#title").evaluate(el => el.value);
    if (payload.component_preserve) {{
      const category = await tab.playwright.locator('#category').evaluate(el => el.value);
      const currentTaxonomy = await readWebsiteTaxonomy(tab);
      if (finalTitle !== payload.component_preserve.title || category !== payload.component_preserve.category ||
          Object.entries(payload.component_preserve.fields).some(([key, value]) => currentTaxonomy[key].current !== value))
        throw new Error('组分更新提交前网站标题、分类或标签已变化');
    }}
    if (Object.keys(taxonomy).length) await verifyWebsiteTaxonomy(tab, taxonomy);
    if (!payload.expected_title_parts.every(part => finalTitle.toLocaleLowerCase().includes(String(part).toLocaleLowerCase()))) {{
      throw new Error("提交前标题身份已改变，停止提交");
    }}

    stepStarted = Date.now();
    const saveUrl = payload.create
      ? payload.edit_url.replace(/\/nodes\/.*$/, '/nodes/api/posts/')
      : payload.edit_url.replace(/\/nodes\/edit\/(\d+)\/$/, '/nodes/api/posts/$1/update/');
    const saveMethod = payload.create ? 'POST' : 'PUT';
    const matchesSave = request => request.url() === saveUrl && request.method() === saveMethod;
    const receipt = typeof dbCodeBookOperationReceipt !== 'undefined' ? dbCodeBookOperationReceipt : {{}};
    receipt.save_request_seen = false;
    // Attach before clicking. Both waits handle rejection even if the other finishes first.
    tab.playwright.waitForEvent('request', {{predicate:matchesSave, timeoutMs:30000}})
      .then(() => {{receipt.save_request_seen = true;}}, () => {{}});
    const saveResponse = tab.playwright.waitForResponse(response => matchesSave(response.request()),
      {{timeoutMs:30000}}).then(async response => {{
        let data = null, bodyError = null;
        try {{ data = await response.json(); }} catch (error) {{bodyError = String(error);}}
        const evidence = {{url:saveUrl, method:saveMethod, http_status:response.status(),
          status:typeof data?.status === 'string' ? data.status : null,
          message:typeof data?.message === 'string' ? data.message.slice(0, 1000) : null,
          body_error:bodyError}};
        receipt.save_response = evidence;
        // A successful HTTP response still requires the correct article URL below.
        return {{evidence, accepted:response.ok() && data?.status !== 'error',
          rejected:!response.ok() || data?.status === 'error'}};
      }}).catch(error => ({{error:String(error)}}));
    const returned = tab.playwright.waitForURL(
      payload.success_url_pattern, {{ timeoutMs: 30000, waitUntil: "commit" }}
    ).then(() => ({{}}), error => ({{error:String(error)}}));
    submissionStarted = true;
    if (typeof dbCodeBookOperationReceipt !== 'undefined') {{
      dbCodeBookOperationReceipt.submission_requested = true;
      dbCodeBookOperationReceipt.verified = {{edit_url_verified:true, title_verified:true,
        body_verified:true, attachment_order_verified:true}};
    }}
    if (payload.create) {{
      await tab.playwright.getByRole("button", {{ name: /发布文章/ }}).click({{ noWaitAfter: true }});
    }} else {{
      await tab.playwright.getByRole("button", {{ name: "更新文章" }}).click({{ noWaitAfter: true }});
    }}
    const saved = await saveResponse;
    if (!saved.accepted) {{
      return {{ok:false, status:saved.rejected ? 'SYNC_SAVE_REJECTED' : 'SUBMISSION_UNCERTAIN',
        phase:'submit', sync_started_at:payload.sync_started_at, sync_run_id:payload.sync_run_id,
        sync_attempt:payload.sync_attempt, preload_sha256:payload.preload_sha256,
        save_request_seen:receipt.save_request_seen, save_response:saved.evidence || null,
        error:saved.evidence?.message || saved.error || '保存响应无法确认成功',
        browser_elapsed_ms:Date.now()-startedAt,
        next_action:saved.rejected ? 'report_save_error' : 'sync-observe',
        content_rollback_status:'NOT_VERIFIED'}};
    }}
    const navigation = await returned;
    const postUrl = await tab.url();
    if (!validDbCodeBookPostUrl(postUrl, payload)) {{
      return {{ok:false, status:'SUBMISSION_UNCERTAIN', phase:'submit',
        sync_started_at:payload.sync_started_at, sync_run_id:payload.sync_run_id,
        sync_attempt:payload.sync_attempt, preload_sha256:payload.preload_sha256,
        save_request_seen:receipt.save_request_seen, save_response:saved.evidence,
        error:navigation.error || `提交后未返回文章地址：${{postUrl}}`,
        browser_elapsed_ms:Date.now()-startedAt, next_action:'sync-observe',
        content_rollback_status:'NOT_VERIFIED'}};
    }}
    timings.submit_and_return_ms = Date.now() - stepStarted;
    const finishedAt = Date.now();
    return {{
      ok: true,
      status: "ARTICLE_PAGE_RETURNED",
      save_response: saved.evidence,
      sync_started_at: payload.sync_started_at,
      sync_run_id: payload.sync_run_id,
      sync_attempt: payload.sync_attempt,
      preload_sha256: payload.preload_sha256,
      post_url: postUrl,
      browser_elapsed_ms: finishedAt - startedAt,
      dispatch_latency_ms: dispatchLatencyMs,
      sync_elapsed_to_browser_return_ms: syncStartedAt !== null
        ? finishedAt - syncStartedAt
        : null,
      timing_breakdown_ms: timings,
      quality_checks: {{
        edit_url_verified: true,
        title_verified: true,
        body_verified: true,
        attachment_order_verified: true,
        article_page_returned: true
      }},
      body_length_utf16: body.length,
      taxonomy,
      attachments: actualNames,
      attachments_preserved: keep,
      attachment_signatures: payload.attachments.map(item => ({{name: item.name, sha256: item.sha256}}))
    }};
  }} catch (error) {{
    if (!checkpoint && !submissionStarted && !payload.identity_title_exact) {{
      try {{ await tab.goto(payload.edit_url); }} catch {{}}
    }}
    throw error;
  }}
}}'''
    helper_script = (Path(__file__).with_name("website_taxonomy.js").read_text(encoding="utf-8")
                     + "\n" + helper_script)
    preload_script = helper_script + rf'''
var dbCodeBookSyncPreflightTab = await resolveDbCodeBookTab({existing_tab_match_json});
await verifyPreparedIdentity(dbCodeBookSyncPreflightTab, {json.dumps(payload, ensure_ascii=False)});
nodeRepl.write(JSON.stringify({{
  ok: true,
  status: "SYNC_TAB_READY",
  url: await dbCodeBookSyncPreflightTab.url()
}}));'''
    action = {
        "existing_tab_match": existing_tab_match,
        "browser_binding": "dbCodeBookBrowser",
        "payload": payload,
        "preload_sha256": hashlib.sha256(
            helper_script.encode("utf-8")
        ).hexdigest(),
    }
    if include_preload:
        action["preload_script"] = preload_script
    payload["preload_sha256"] = action["preload_sha256"]
    if sync_started_at is not None:
        payload_json = json.dumps(payload, ensure_ascii=False)
        existing_tab_match_json = json.dumps(existing_tab_match, ensure_ascii=False)
        action["run_script"] = rf'''var dbCodeBookSyncPayload = {payload_json};
var dbCodeBookSyncTab = await resolveDbCodeBookTab({existing_tab_match_json});
var dbCodeBookSyncResult = await syncDbCodeBookPost(dbCodeBookSyncTab, dbCodeBookSyncPayload);
nodeRepl.write(JSON.stringify(dbCodeBookSyncResult));'''
    return action


def add_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--formal-dir", required=True, type=Path)
    parser.add_argument("--process-dir", required=True, type=Path)
    parser.add_argument("--topic-id", required=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Initialize or verify the full-text readability publication gate."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    preview = subparsers.add_parser("preview", help="Read note text even if checks failed; never creates audit or publication permission")
    preview.add_argument("--note", type=Path, required=True)
    impact_parser = subparsers.add_parser("init-impact")
    impact_parser.add_argument("--process-dir", required=True, type=Path)
    impact_parser.add_argument("--topic-id", required=True)
    impact_parser.add_argument("--overwrite", action="store_true")
    impact_parser.add_argument("--question-group", action="append", help="Create one empty, correctly named question-group object; repeat for each actual group")
    impact_check = subparsers.add_parser("check-impact")
    add_common_arguments(impact_check)

    init_parser = subparsers.add_parser("init")
    add_common_arguments(init_parser)
    init_parser.add_argument("--note", required=True)
    init_parser.add_argument("--r-script", required=True)
    init_parser.add_argument("--analysis-db", required=True)
    init_parser.add_argument("--analysis-codebook", required=True)
    init_parser.add_argument("--overwrite", action="store_true")
    init_parser.add_argument("--preserve-reader", action="store_true")

    reader_parser = subparsers.add_parser("init-reader")
    add_common_arguments(reader_parser)
    reader_parser.add_argument("--note", required=True)
    reader_parser.add_argument("--overwrite", action="store_true")

    check_parser = subparsers.add_parser("check")
    add_common_arguments(check_parser)
    check_parser.add_argument("--report", type=Path)
    check_parser.add_argument("--order-only", action="store_true", help="Verify an existing historical permutation receipt; preserve names, values and definition content")
    check_parser.add_argument("--summary-only", action="store_true", help="Verify an existing historical introduction receipt and exact preservation of other artifacts")
    check_parser.add_argument("--component-only", action="store_true", help="Verify an existing historical component-display receipt")
    check_parser.add_argument("--metadata-only", action="store_true", help="Verify an existing historical metadata receipt against its retained baseline")

    verify_parser = subparsers.add_parser("verify-ready")
    add_common_arguments(verify_parser)
    verify_parser.add_argument("--start-sync", action="store_true")
    verify_parser.add_argument("--order-only", action="store_true", help="Recheck the historical permutation-only publication scope")
    verify_parser.add_argument("--summary-only", action="store_true", help="Recheck the historical introduction-only publication scope")
    verify_parser.add_argument("--component-only", action="store_true", help="Recheck the historical component-display publication scope")
    verify_parser.add_argument("--metadata-only", action="store_true", help="Recheck the historical metadata publication scope")
    verify_parser.add_argument("--database")
    verify_parser.add_argument("--topic-name")
    verify_parser.add_argument("--post-id")
    verify_parser.add_argument("--edit-id", help="Editor ID observed by opening Edit from the original article; does not change expected article identity")
    verify_parser.add_argument("--create", action="store_true")
    verify_parser.add_argument("--directory-tag")
    verify_parser.add_argument("--cross-database-topic")
    verify_parser.add_argument("--taxonomy-plan", type=Path, help="Current dropdown choices; creation requires reviewed options and reason")
    verify_parser.add_argument("--base-url")
    verify_parser.add_argument("--website-title")
    verify_parser.add_argument("--website-prepare", type=Path, help="Current WEBSITE_EDITOR_READY result for an existing article")
    verify_parser.add_argument("--without-data-attachment", action="store_true", help="Omit the analysis data attachment for an explicit user instruction; local data validation and the codebook attachment remain required")
    verify_parser.add_argument("--component-prepare", type=Path, help="Current website-prepare result for component-only synchronization")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.command == "preview":
        print(author_review_text(args.note.read_text(encoding="utf-8-sig")))
        return 0
    sync = None
    sync_requested = args.command == "verify-ready" and args.start_sync
    browser_target_requested = args.command == "verify-ready" and any(
        (args.database, args.topic_name, args.post_id, args.base_url, args.create, args.website_prepare)
    )
    try:
        if args.command == "verify-ready" and args.component_only:
            if args.without_data_attachment:
                fail("component-only requires the existing two-attachment policy")
            if args.create or args.directory_tag or args.cross_database_topic or args.taxonomy_plan:
                fail("component-only preserves existing title and taxonomy")
            if browser_target_requested and (not args.component_prepare or not args.website_title or not args.edit_id):
                fail("component-only requires current website-prepare result, original title and editor identity")
        if browser_target_requested:
            if not all((args.database, args.topic_name, args.post_id or args.create, args.base_url)):
                fail(
                    "browser sync preparation requires --database, --topic-name, "
                    "--post-id and --base-url"
                )
        if args.command == "init-impact":
            result = initialize_impact(
                args.process_dir,
                args.topic_id,
                overwrite=args.overwrite,
                question_group_names=args.question_group,
            )
        elif args.command == "check-impact":
            result = {"ok": True, "impact": validate_impact(args.formal_dir, args.process_dir, args.topic_id)}
        elif args.command == "init":
            result = initialize_audit(
                args.formal_dir,
                args.process_dir,
                args.topic_id,
                {
                    "note": args.note,
                    "public_r": args.r_script,
                    "analysis_db": args.analysis_db,
                    "analysis_codebook": args.analysis_codebook,
                },
                overwrite=args.overwrite,
                preserve_reader=args.preserve_reader,
            )
        elif args.command == "init-reader":
            result = initialize_reader_review(
                args.formal_dir,
                args.process_dir,
                args.topic_id,
                args.note,
                overwrite=args.overwrite,
            )
        elif args.command == "check":
            result = validate_audit(
                args.formal_dir,
                args.process_dir,
                args.topic_id,
                report_path=args.report,
                order_only=args.order_only,
                summary_only=args.summary_only,
                metadata_only=args.metadata_only,
                component_only=args.component_only,
            )
        else:
            result = verify_existing_readiness(
                args.formal_dir,
                args.process_dir,
                args.topic_id,
                without_data_attachment=args.without_data_attachment,
                order_only=args.order_only,
                summary_only=args.summary_only,
                metadata_only=args.metadata_only,
                component_only=args.component_only,
            )
            if browser_target_requested:
                website_prepare = json.loads(args.website_prepare.read_text(encoding="utf-8-sig")) if args.website_prepare else None
                if args.component_only:
                    page = json.loads(args.component_prepare.read_text(encoding="utf-8-sig"))
                    previous = result["upload"].get("previous_sync", {})
                    expected_post = args.base_url.rstrip("/") + "/nodes/post/" + args.post_id + "/"
                    expected_edit = args.base_url.rstrip("/") + "/nodes/edit/" + args.edit_id + "/"
                    if (page.get("ok") is not True or page.get("status") != "WEBSITE_EDITOR_READY"
                        or page.get("authenticated") is not True or page.get("create") is not False
                        or str(page.get("post_id")) != args.post_id or str(page.get("edit_id")) != args.edit_id
                        or page.get("url") != expected_edit or page.get("title") != args.website_title
                        or not isinstance(page.get("category"), str) or not page["category"]
                        or page.get("attachment_count") != 2 or previous.get("post_url") != expected_post):
                        fail("component-only website preparation does not match the original post, editor or title")
                    fields = page.get("fields", {})
                    if any(not isinstance(fields.get(k, {}).get("current"), str) for k in ("directory_tag", "cross_database_topic")):
                        fail("component-only website preparation lacks original taxonomy")
                    files = result["upload"]["attachments"]
                    names = [Path(x["path"]).name for x in files]
                    signatures = [{"name": Path(x["path"]).name, "sha256": sha256_file(Path(x["path"]))} for x in files]
                    if (len(files) != 2 or names != previous.get("attachments")
                        or signatures != previous.get("attachment_signatures")):
                        fail("component-only existing attachment signatures do not match")
                    result["upload"]["component_preserve"] = {
                        "title": page["title"], "category": page["category"],
                        "fields": {k: fields[k]["current"] for k in ("directory_tag", "cross_database_topic")},
                        "attachment_names": names,
                    }
                    component_receipt = json.loads((args.process_dir / 'component_display_update.json').read_text(encoding='utf-8-sig'))
                    baseline_path = Path(component_receipt['baseline'])
                    baseline = json.loads(baseline_path.read_text(encoding='utf-8-sig'))
                    before_note = (baseline_path.parent / baseline['note']).read_bytes().decode('utf-8-sig').replace('\r\n', '\n')
                    result["upload"]["component_preserve"]["previous_body_sha256"] = hashlib.sha256(before_note.encode('utf-8')).hexdigest()
                source_language = source_dataset = None
                if args.database.casefold() in {"klosa", "nhis"}:
                    source_context = json.loads((args.process_dir / SOURCE_RECORD_NAME).read_text(encoding="utf-8-sig"))
                    source_language = source_context.get("language")
                    source_dataset = source_context.get("dataset_id")
                prepared_action = build_cua_sync_action(
                    result["upload"], args.base_url, args.post_id, args.database,
                    args.topic_id, args.topic_name, args.website_title,
                    create=args.create, directory_tag=args.directory_tag,
                    edit_id=args.edit_id,
                    language=source_language,
                    dataset_id=source_dataset,
                    website_prepare=website_prepare,
                    cross_database_topic=args.cross_database_topic,
                    taxonomy_plan=json.loads(args.taxonomy_plan.read_text(encoding="utf-8-sig")) if args.taxonomy_plan else None,
                )
                if sync_requested:
                    import execution_report

                    sync = execution_report.begin_website_sync(
                        args.process_dir, args.database, args.topic_id,
                        args.topic_name,
                    )
                    browser_action = build_cua_sync_action(
                        result["upload"], args.base_url, args.post_id,
                        args.database, args.topic_id, args.topic_name,
                        args.website_title, sync["started_at"], include_preload=False,
                        create=args.create, directory_tag=args.directory_tag,
                        edit_id=args.edit_id,
                        language=source_language,
                        dataset_id=source_dataset,
                        website_prepare=website_prepare,
                        cross_database_topic=args.cross_database_topic,
                        taxonomy_plan=json.loads(args.taxonomy_plan.read_text(encoding="utf-8-sig")) if args.taxonomy_plan else None,
                        sync_run_id=sync["run_id"], sync_attempt=sync["attempt"],
                    )
                    result = {"ok": True, "status": result["status"],
                              "topic_id": result["topic_id"],
                              "browser_action": browser_action,
                              "execution": sync}
                else:
                    result = {"ok": True, "status": result["status"],
                              "topic_id": result["topic_id"],
                              "browser_action": prepared_action}
    except (OSError, ValueError, json.JSONDecodeError) as error:
        if sync:
            execution_report.command_issue(argparse.Namespace(
                process_dir=str(args.process_dir), stage_id="website_sync",
                kind="abnormal", description=str(error),
                impact="发布前检查未通过，没有开始网站写入。",
                resolution="修正对应成果或审核记录后再执行同步。", status="open",
            ))
            execution_report.command_stage_finish(argparse.Namespace(
                process_dir=str(args.process_dir), stage_id="website_sync",
                status="failed", summary=["发布前检查未通过；未操作网站。"], output=[],
            ))
            execution_report.command_finish(argparse.Namespace(
                process_dir=str(args.process_dir), status="stopped",
                summary=["网站未更新；发布前检查失败，原因已记录。"],
            ))
        print(f"READABILITY_GATE_FAIL: {error}", file=sys.stderr)
        return 1
    # Keep machine-consumed stdout code-page independent on Windows shells.
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
