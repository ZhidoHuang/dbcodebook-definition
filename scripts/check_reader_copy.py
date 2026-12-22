"""Check reader content at copy, rendering-input, and publication boundaries."""

from __future__ import annotations

import argparse
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from definition_display import resolve_display_policy, confirmed_result_label
from reference_format import reference_items, render_references
from questionnaire_groups import period_keys, original_options, question_matches, question_identifiers, unverified_question_periods
from questionnaire_groups import validate_shared_option_rows
from questionnaire_groups import question_identity, validate_display_titles
from questionnaire_display import original_option_comparison, validate_uncoded_reference, validate_following_option_evidence
from questionnaire_display import validate_display_sequence, display_route_destination
from questionnaire_display import (requires_questionnaire_display, display_question, display_answers, cross_period_options,
    shared_question_info, referenced_options, referenced_jump_options,
    rendered_when_matches, jump_descriptions, is_plain_paraphrase, validate_paraphrase, validate_paraphrase_display)


NO_INSIGHT = "本主题没有需要单独提示的主题级边界"
REQUIRED_FIELDS = ("定义", "定义逻辑", "分类")
FIELDS = (*REQUIRED_FIELDS, "注意点")
CIRCLED_NUMBERS = "".join(chr(n) for start, end in ((0x2460, 0x2473), (0x3251, 0x325f), (0x32b1, 0x32bf))
                          for n in range(start, end + 1))


class Element:
    def __init__(self, tag="root", attrs=()):
        self.tag = tag
        self.attrs = dict(attrs)
        self.children = []

    def text(self):
        if self.tag in {"style", "script"}:
            return ""
        return "".join(c if isinstance(c, str) else c.text() for c in self.children)

    def find(self, predicate):
        for child in self.children:
            if isinstance(child, Element):
                if predicate(child):
                    yield child
                yield from child.find(predicate)


class Document(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.root = Element()
        self.stack = [self.root]
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        element = Element(tag, attrs)
        self.stack[-1].children.append(element)
        if tag not in {"br", "hr", "img", "input", "meta", "link", "wbr"}:
            self.stack.append(element)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Element(tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def visible_markup(text):
    # Markdown code in a mixed Markdown/HTML note must survive HTML parsing.
    text = re.sub(r"`([^`]+)`", lambda m: "<code>" + escape(m[1]) + "</code>", str(text))
    root = Document(text).root
    for badge in root.find(lambda e: "data-summary-number" in e.attrs):
        number = badge.attrs["data-summary-number"]
        if not re.fullmatch(r"[1-9][0-9]*", number) or badge.text() != number:
            raise ValueError("摘要编号属性与可见数字不一致")
        badge.children = [f"[[序号:{number}]]"]
    return root.text()


def summary_number_tokens(text):
    """Compare the same ordinal across native circles and rendered badges."""
    text = re.sub("[" + CIRCLED_NUMBERS + "]",
                  lambda m: f"[[序号:{CIRCLED_NUMBERS.index(m[0]) + 1}]]", text)
    return re.sub(r"([0-9]+)\u20dd", lambda m: f"[[序号:{m[1]}]]", text)


def normalized(text):
    # Only presentation differences are ignored. Codes, names, values and
    # punctuation stay significant; this is not a semantic quality judgement.
    text = re.sub(r"(?m)^\s*[-*]\s+", "", str(text))
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    return re.sub(r"\s+", "", text)


def table_cells(line):
    """Split a Markdown row without splitting escaped pipes or inline code."""
    cells, cell, ticks = [], [], 0
    i = 0
    line = line.strip()
    while i < len(line):
        char = line[i]
        if char == "\\" and i + 1 < len(line):
            cell.append(line[i:i + 2])
            i += 2
            continue
        if char == "`":
            ticks ^= 1
        if char == "|" and not ticks:
            cells.append("".join(cell).strip())
            cell = []
        else:
            cell.append(char)
        i += 1
    cells.append("".join(cell).strip())
    if line.startswith("|"):
        cells.pop(0)
    if line.endswith("|") and not line.endswith("\\|"):
        cells.pop()
    return [value.replace(r"\|", "|") for value in cells]


def number_criteria_cell_items(cell):
    # Only explicit list items are numbered. A literal <br> inside code is not a break.
    parts = re.split(r"<br>(?=(?:[^`]*`[^`]*`)*[^`]*$)", cell)
    items = [re.fullmatch(r"\s*-\s+(.+\S|\S)\s*", part) for part in parts]
    if len(items) < 2 or not all(items):
        return cell
    return "<br>".join(
        f"{CIRCLED_NUMBERS[i] if i < len(CIRCLED_NUMBERS) else str(i + 1) + '.'} {item[1]}"
        for i, item in enumerate(items)
    )


def criteria_blocks(text, *, number_cell_items=False, context="Criteria"):
    """Keep table cells structured; ordinary lines retain their existing format."""
    lines = text.splitlines()
    result, i = [], 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue
        delimiters = table_cells(lines[i + 1]) if i + 1 < len(lines) else []
        if "|" in line and delimiters and all(re.fullmatch(r":?-{3,}:?", d) for d in delimiters):
            header = table_cells(line)
            if len(header) != len(delimiters):
                raise ValueError(f"{context} 表格表头与分隔行列数不同")
            align = ["center" if d.startswith(":") and d.endswith(":") else
                     "right" if d.endswith(":") else "left" for d in delimiters]
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                row = table_cells(lines[i])
                if len(row) != len(header):
                    raise ValueError(f"{context} 表格数据行与表头列数不同")
                rows.append([number_criteria_cell_items(cell) for cell in row] if number_cell_items else row)
                i += 1
            result.append(dict(type="table", header=header, rows=rows, align=align))
        else:
            result.append(dict(type="text", text=line))
            i += 1
    return result


def questionnaire_design_blocks(text):
    result = []
    for paragraph in re.split(r"\n[ \t]*\n", text):
        first = True
        for block in criteria_blocks(paragraph, context="问卷设计"):
            if block["type"] == "text" and result and result[-1]["type"] == "text" and not first:
                result[-1]["text"] += "\n" + block["text"]
            else:
                result.append(block)
            first = False
    return result


def criteria_cell_comparable(text):
    text = re.sub(r"`([^`]+)`", lambda m: m[1].replace("<br>", "&lt;br&gt;"), text)
    return normalized(text)


def criteria_comparable(text, *, number_cell_items=False):
    blocks = criteria_blocks(text, number_cell_items=number_cell_items)
    for block in blocks:
        if block["type"] == "table":
            block.pop("align")  # Alignment is presentation, not source content.
            block["header"] = [criteria_cell_comparable(c) for c in block["header"]]
            block["rows"] = [[criteria_cell_comparable(c) for c in row] for row in block["rows"]]
        else:
            block["text"] = normalized(block["text"])
    # Preserve old whitespace tolerance for prose, but keep table boundaries.
    merged = []
    for block in blocks:
        if block["type"] == "text" and merged and merged[-1]["type"] == "text":
            merged[-1]["text"] += block["text"]
        else:
            merged.append(block)
    return merged


INSIGHT_MARKER = r"(?:[①②③④⑤⑥⑦⑧⑨⑩]|[0-9]+[、.)．](?=[ \t]|$))[ \t]*"


def insight_items(text):
    items = re.split(r"\r?\n[ \t]*\r?\n|\r?\n(?=[ \t]*" + INSIGHT_MARKER + ")", text)
    return [re.sub(r"^\s*" + INSIGHT_MARKER, "", item).strip()
            for item in items if item.strip()]


def insight_markup_content(markup, expected):
    """Check the generated list, rather than merely ignoring its numbering."""
    root = Document(markup).root if isinstance(markup, str) else markup
    bodies = list(root.find(lambda e: e.attrs.get("data-summary-insight-body") == "true"))
    if not bodies:
        return visible_markup(markup) if isinstance(markup, str) else ""
    items = list(bodies[0].find(lambda e: e.attrs.get("data-summary-insight-paragraph") == "true"))
    if len(items) != len(insight_items(expected)):
        raise ValueError("小book 条目数与文案分段不一致")
    content = []
    for i, item in enumerate(items, 1):
        numbers = list(item.find(lambda e: "summary-insight-number" in e.attrs.get("class", "").split()))
        texts = list(item.find(lambda e: "summary-insight-text" in e.attrs.get("class", "").split()))
        if len(numbers) != 1 or numbers[0].text() != f"{i}." or len(texts) != 1:
            raise ValueError("小book 必须由生成器逐条顺序编号，并与正文分列")
        if "display:flex" not in item.attrs.get("style", "").replace(" ", ""):
            raise ValueError("小book 缺少编号与正文分列的缩进结构")
        if normalized(item.text()) != normalized(numbers[0].text() + texts[0].text()):
            raise ValueError("小book 条目存在未核对的额外文字")
        content.append(texts[0].text())
    if normalized(bodies[0].text()) != normalized("".join(item.text() for item in items)):
        raise ValueError("小book 存在未归入条目的文字")
    return "\n\n".join(content)



def route_matches(destination, description, period=None, *, allow_topic_exit=False, uncoded_when=None):
    # Ignore presentation whitespace symmetrically while retaining identifier
    # boundaries: DA002 must never match DA0020 or XDA002.
    target = normalized(destination)
    if not target:
        return False
    if uncoded_when is not None:
        # An option row starts at the arrow. An upstream instruction also has
        # the recorded condition. Consume only one arrow, then match all of
        # the destination so neither a subquestion nor a second route can hide.
        shown = normalized(description).removeprefix(normalized(uncoded_when))
        shown = shown.lstrip("，,：:").removeprefix("→").rstrip("。.!！")
        target = target.rstrip("。.!！")
        if allow_topic_exit and shown in {"结束该主题", f"结束该主题（{target}）", f"结束该主题({target})"}:
            return True
        return shown == target
    # Strip the same Markdown presentation as normalized(), but keep spaces
    # here so an English word before DN005 does not become an identifier prefix.
    description = re.sub(r"`([^`]+)`", r"\1", str(description))
    description = re.sub(r"\*\*(.*?)\*\*", r"\1", description)
    # This exception is enabled only after shared display validation has checked
    # the period-specific exit evidence. Do not accept arbitrary '结束' prose.
    if allow_topic_exit and re.fullmatch(r'\s*结束该主题[。.!！]?\s*', description.split('→')[-1]):
        return True
    pattern = r"(?<![A-Za-z0-9_])" + r"\s*".join(re.escape(c) for c in target) + r"(?![A-Za-z0-9_])"
    if period is not None:
        # A visibly scoped target may carry a different question number in another year.
        source_id = re.sub(r"^第\s*(\d+)\s*题$", r"\1", str(destination).strip())
        target_id = re.fullmatch(r"([A-Za-z0-9_][A-Za-z0-9_.-]*)(?:[（(][^）)]+[）)])?", source_id)
        scoped = re.search(r"([A-Za-z0-9_][A-Za-z0-9_.-]*\s*[（(](?:\d{4}|Wave\s*\d+)[^）)]*[）)](?:\s*[／/]\s*[A-Za-z0-9_][A-Za-z0-9_.-]*\s*[（(][^）)]+[）)])*)", description, re.I)
        if target_id and scoped:
            return question_matches(scoped[1], target_id[1], period)
    return re.search(pattern, description) is not None


def sections(text, level):
    # Keep source offsets while excluding fenced code from document headings.
    view = []
    fence = None
    for line in text.splitlines(keepends=True):
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})(.*?)(?:\r?\n)?$", line)
        if fence is None and opening:
            fence = opening[1]
            view.append(re.sub(r"[^\r\n]", " ", line))
        elif fence is not None:
            view.append(re.sub(r"[^\r\n]", " ", line))
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*(?:\r?\n)?", line):
                fence = None
        else:
            view.append(line)
    matches = list(re.finditer(rf"(?m)^{'#' * level} (.+?)[ \t\r]*$", "".join(view)))
    result = {}
    for i, match in enumerate(matches):
        name = match[1].strip().strip("`")
        if name in result:
            raise ValueError(f"文案重复栏目：{name}")
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        result[name] = text[match.end():end].strip()
    return result


def check_tree_result_order(summary, variables, display_names, *, require_explicit=False,
                            tree_omission_reason=None, result_spec=None):
    """Use explicit result identities; retain exact-name matching for old trees."""
    def identity_text(text):
        return re.sub(r"\s+", "", text).translate(str.maketrans({"（": "(", "）": ")", "μ": "µ"}))

    nodes = []
    unit_metadata = []
    ancestor_names = []
    has_tree = False
    for block in summary_blocks(summary, include_ancestors=require_explicit):
        if block["type"] != "code_tree":
            continue
        has_tree = True
        root = Document(block.get("role_html", "")).root
        result_position = 0
        for i, node in enumerate(root.children):
            if not isinstance(node, Element) or node.attrs.get("data-tree-role") != "result":
                continue
            meta = ""
            unit_meta = ""
            for sibling in root.children[i + 1:]:
                if isinstance(sibling, str):
                    if sibling.strip() or "\n" in sibling:
                        break
                elif sibling.attrs.get("data-tree-role") == "meta":
                    value = sibling.text()
                    meta += value
                    # Periods use square brackets; keep them out of the unit comparison.
                    if not value.strip().startswith("["):
                        unit_meta += value
                    if not require_explicit and not (result_spec or {}).get(node.attrs.get("data-tree-variable"), {}).get("unit"):
                        break
                else:
                    break
            if result_position in block.get("unitless_result_positions", []):
                meta += "（无单位）"  # Explicit input declaration, omitted from the rendered tree.
            nodes.append((node.text(), meta, node.attrs.get("data-tree-variable")))
            unit_metadata.append(unit_meta)
            paths = block.get("result_ancestors")
            ancestor_names.append(paths[result_position] if paths else ())
            result_position += 1
    if not has_tree:
        if require_explicit:
            if not isinstance(tree_omission_reason, str) or not tree_omission_reason.strip():
                raise ValueError("未展示关系树：须按树使用条件作出判断，并在来源记录 tree_omission_reason 中填写具体省略理由")
            return {"scope": "no_tree", "omission_reason": tree_omission_reason.strip()}
        return {"scope": "no_tree"}
    if not nodes:
        raise ValueError("关系树没有 result 标记，无法核对最终变量及顺序")
    if require_explicit and any(variable is None for _, _, variable in nodes):
        raise ValueError("关系树最终结果须显式绑定变量：[[result:变量名|显示名称]]")
    if any(variable is not None for _, _, variable in nodes):
        mapped = [variable for _, _, variable in nodes]
        if any(variable not in variables for variable in mapped):
            raise ValueError(f"关系树变量身份未登记或缺失：{[v for v in mapped if v not in variables]}")
        actual = list(dict.fromkeys(mapped))
        if actual != list(variables):
            raise ValueError(f"关系树最终变量或顺序不一致：树={actual}，定义={list(variables)}")
        if require_explicit:
            for (label, meta, variable), ancestors in zip(nodes, ancestor_names):
                confirmed = display_names.get(variable)
                # Only a displayed result on this path can supply an omitted prefix.
                names = {identity_text(label)}
                for parent in ancestors:
                    names.add(identity_text(parent + label))
                    # A shared model can qualify two different measures, e.g.
                    # “8 项 KDM 生物学年龄” and “8 项 KDM 年龄差”.
                    parts = parent.rsplit(maxsplit=1)
                    if len(parts) == 2 and isinstance(confirmed, str) and confirmed.startswith(parts[0] + " "):
                        names.add(identity_text(parts[0] + label))
                if not isinstance(confirmed, str) or identity_text(confirmed) not in names:
                    raise ValueError(f"关系树/{variable} 显示名与已确认 display_name 不一致：树={label}，方案={confirmed}")
                values = re.findall(r"[（(]([^（）()]+)[）)]", meta)
                if not any(value.strip() for value in values):
                    raise ValueError(f"关系树/{variable} 缺少取值或单位 meta：在名称旁用圆括号填写，不以时期代替")
        units_checked = []
        for (_, meta, variable), unit_meta in zip(nodes, unit_metadata):
            unit = (result_spec or {}).get(variable, {}).get("unit")
            if unit:
                # Match the agreed display unit. Do not infer or convert units.
                meta_value = identity_text(unit_meta)
                unit_value = identity_text(unit)
                range_prefix = r"(?:[<>≤≥]?[+-]?\d+(?:\.\d+)?(?:[–—~～-][+-]?\d+(?:\.\d+)?)?)?"
                if not re.fullmatch(r"\(" + range_prefix + re.escape(unit_value) + r"\)", meta_value):
                    raise ValueError(f"关系树/{variable} 单位与方案不一致：树={meta}，方案={unit}")
                if variable not in units_checked:
                    units_checked.append(variable)
        return {"scope": "explicit_results", "variables": actual, "references": len(nodes) - len(actual),
                "units_checked": units_checked}
    if set(display_names) != set(variables) or any(not isinstance(v, str) or not v.strip() for v in display_names.values()):
        raise ValueError("最终变量缺少完整 display_name 对应，不能猜测树节点身份")
    lookup = {identity_text(label): variable for variable, label in display_names.items()}
    if len(lookup) != len(display_names):
        raise ValueError("最终变量 display_name 重复，不能唯一对应树节点")
    mapped, unknown = [], []
    for label, meta, _ in nodes:
        candidates = {lookup[key] for key in {identity_text(label), identity_text(label + meta)} if key in lookup}
        if len(candidates) != 1:
            unknown.append(label + meta)
        else:
            mapped.append(next(iter(candidates)))
    if unknown:
        raise ValueError(f"关系树名称不在已确认显示名中或对应不唯一：{list(dict.fromkeys(unknown))}")
    actual = list(dict.fromkeys(mapped))
    if actual != list(variables):
        raise ValueError(f"关系树最终变量或顺序不一致：树={actual}，定义={list(variables)}")
    return {"scope": "marked_results", "variables": actual, "references": len(nodes) - len(actual)}


TREE_ROLE = re.compile(r'\[\[([a-z]+):((?:\[[^\[\]\n]*\]|[^\[\]\n])+)\]\]')


def semantic_tree(text):
    """Explicit roles only; connectors are syntax, never inferred result names."""
    roles = {"result", "component", "relation", "meta"}
    pieces, plain = [], []
    def add(value, role=None):
        variable = None
        if role == "result" and "|" in value:
            variable, value = value.split("|", 1)
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]*", variable) or not value.strip():
                raise ValueError("关系树 result 需填写有效变量名和非空显示名")
        plain.append(value)
        if role:
            identity = f' data-tree-variable="{escape(variable, quote=True)}"' if variable else ""
            pieces.append(f'<span data-tree-role="{role}"{identity}>{escape(value)}</span>')
        else:
            pieces.append(re.sub(r'([│├└─┐┘┬┤→←]+)', r'<span data-tree-role="connector">\1</span>', escape(value)))
    offset = 0
    for match in TREE_ROLE.finditer(text):
        add(text[offset:match.start()])
        if match[1] not in roles:
            raise ValueError('未知关系树角色：' + match[1])
        add(match[2], match[1])
        offset = match.end()
    add(text[offset:])
    if '[[' in ''.join(plain) or ']]' in ''.join(plain):
        raise ValueError('关系树角色标记不完整')
    block = {"type": "code_tree", "text": ''.join(plain)}
    if offset:
        block['role_html'] = ''.join(pieces)
    return block


def outline_tree(text, *, include_ancestors=False):
    """Generate branch connectors from an indented outline, preserving content."""
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0].startswith((" ", "\t", "- ")):
        raise ValueError("tree 首行填写主题或结果名称，不缩进")
    headers, nodes = [lines[0]], []
    for line in lines[1:]:
        if "\t" in line:
            raise ValueError("tree 层级使用两个空格，不使用 Tab")
        match = re.fullmatch(r"( *)- (\S.*)", line)
        if not match:
            if not nodes and re.fullmatch(r"\[\[(?:relation|meta|period|component):.+\]\]", line):
                headers.append(line)
                continue
            raise ValueError("tree 分支使用 - 开头，每深入一层增加两个空格")
        depth = len(match[1]) // 2
        if len(match[1]) % 2 or depth > (nodes[-1][0] + 1 if nodes else 0):
            raise ValueError("tree 层级不能跳级，每层使用两个空格")
        nodes.append((depth, match[2]))
    if not nodes:
        raise ValueError("tree 至少包含一个分支")
    if any(re.search(r"[│├└─┐┘┬┤]", line) for line in lines):
        raise ValueError("tree 树线由程序生成；右侧汇合图使用 text")

    # A sibling remains only if the next node at this depth or above is a sibling.
    last = []
    for index, (depth, _) in enumerate(nodes):
        following = next((d for d, _ in nodes[index + 1:] if d <= depth), -1)
        last.append(following != depth)
    rendered, ancestors = list(headers), []
    for index, (depth, content) in enumerate(nodes):
        ancestors = ancestors[:depth]
        prefix = "".join("   " if end else "│  " for end in ancestors)
        rendered.append(prefix + ("└─ " if last[index] else "├─ ") + content)
        ancestors.append(last[index])

    def decorate(match):
        role, value = match[1], match[2].strip()
        pairs = (("[", "]"), ("（", "）"), ("(", ")"))
        for left, right in pairs:
            if value.startswith(left) and value.endswith(right):
                value = value[1:-1].strip()
                break
        if not value:
            raise ValueError("tree 时期或 meta 内容不能为空")
        value = f"[{value}]" if role == "period" else f"（{value}）"
        return "[[meta:" + value + "]]"

    marked = re.sub(r"\[\[(period|meta):((?:\[[^\[\]\n]*\]|[^\[\]\n])+)\]\]",
                    decorate, "\n".join(rendered))
    # Keep explicit unitless declarations for input validation, not for display.
    # Missing metadata must not become an implicit unitless declaration.
    unitless = r"\[\[meta:（(?:无单位|无量纲)）\]\]"
    positions = [marked[:m.start()].count("[[result:") for m in re.finditer(
        r"\[\[result:[^\[\]\n]+\]\][ \t]*" + unitless, marked)]
    marked = re.sub(r"[ \t]*" + unitless, "", marked)
    block = semantic_tree(marked)
    if include_ancestors:
        # Use the outline, never the rendered connectors. A line with multiple
        # results has no unambiguous parent name to pass on to its children.
        paths, stack = [], []
        for depth, content in [(-1, line) for line in headers] + nodes:
            if depth >= 0:
                del stack[depth + 1:]
            labels = [value.partition("|")[2] for role, value in TREE_ROLE.findall(content)
                      if role == "result"]
            paths.extend(tuple(p for p in stack if p) for _ in labels)
            if depth >= 0 or not stack:
                stack.append(labels[0] if len(labels) == 1 else None)
        block["result_ancestors"] = paths
    if positions:
        block["unitless_result_positions"] = positions
    return block


def summary_blocks(text, *, include_ancestors=False):
    """Parse prose and literal trees once; renderers must not reinterpret fences."""
    lines = str(text).splitlines()
    blocks, prose = [], []

    def flush():
        if prose:
            blocks.append({"type": "paragraph", "text": "\n".join(prose)})
            prose.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        fence = re.fullmatch(r" {0,3}(`{3,}|~{3,})(?:(text|plaintext|tree)(?:[ \t]+([^\r\n]+?))?)?[ \t]*", line)
        if fence:
            flush()
            marker, body = fence[1], []
            i += 1
            while i < len(lines) and not re.fullmatch(r" {0,3}" + re.escape(marker[0]) + "{" + str(len(marker)) + r",}[ \t]*", lines[i]):
                body.append(lines[i])
                i += 1
            if i == len(lines):
                raise ValueError("摘要代码树缺少结束围栏")
            if not any(x.strip() for x in body):
                raise ValueError("摘要代码树不能为空")
            content = "\n".join(body)
            block = (outline_tree(content, include_ancestors=include_ancestors)
                     if fence[2] == "tree" else semantic_tree(content))
            if fence[3]:
                block['label'] = fence[3].strip()
            blocks.append(block)
        elif re.match(r" {0,3}(?:`{3,}|~{3,})", line):
            raise ValueError("摘要代码树使用 tree；旧树或右侧汇合图使用无语言或 text 围栏")
        elif line.startswith("    "):
            flush()
            body = []
            while i < len(lines) and (lines[i].startswith("    ") or not lines[i].strip()):
                body.append(lines[i][4:] if lines[i].startswith("    ") else "")
                i += 1
            while body and not body[-1]:
                body.pop()
            blocks.append(semantic_tree("\n".join(body)))
            continue
        elif not line.strip():
            flush()
        else:
            prose.append(line)
        i += 1
    flush()
    return blocks


def summary_prose(text):
    return "\n\n".join(b["text"] for b in summary_blocks(text) if b["type"] == "paragraph")


def validate_summary_numbers(summary, count):
    """Check authored result ordinals only when the final variable count is known."""
    prose = summary_prose(summary)
    # Code and link destinations are literal material, not result badges.
    prose = re.sub(r"(`+)(.+?)\1", "", prose)
    prose = re.sub(r"\]\([^\n)]*\)", "]", prose)
    tokens = summary_number_tokens(prose)
    numbers = [int(n) for n in re.findall(r"\[\[序号:([0-9]+)\]\]", tokens)]
    expected = list(range(1, count + 1))
    if numbers != expected:
        raise ValueError(f"摘要最终变量编号必须按顺序连续为 1..{count}：实际={numbers}")


def rendered_summary_trees(markup):
    trees = []
    for node in Document(markup).root.find(lambda e: e.attrs.get("data-summary-tree") == "true"):
        if node.tag != "pre":
            raise ValueError("摘要代码树必须用 pre 保留换行和缩进")
        trees.append(node.text())
    return trees


def format_category_label(value):
    """Typography only: retain wording, acronyms and proper-name capitalization."""
    value = re.sub(r"[\s_]+", " ", value).strip()
    return value[:1].upper() + value[1:]


def format_copy_categories(criteria, summary):
    """Format actual Criteria values; tree meta keeps its reader-facing wording."""
    for variable, fields in criteria.items():
        text = fields["分类"]
        pattern = r"(?m)^(\s*-\s*\[)([^\]\n]+)(\])"
        original = [m[2] for m in re.finditer(pattern, text)]
        formatted = [format_category_label(x) for x in original]
        if any(not x for x in formatted) or len(set(formatted)) != len(formatted):
            raise ValueError(f"分类标签为空或格式统一后重名：{variable}")
        fields["分类"] = re.sub(pattern, lambda m: m[1] + format_category_label(m[2]) + m[3], text)
    return summary


def format_copy_abbreviations(result, terms):
    """Expand prose first, then trees without moving them in the article."""
    labels = {}
    for line in terms.splitlines():
        if not line.strip():
            continue
        entry = re.fullmatch(r"- ([^|`\n]+?)（([A-Za-z0-9][A-Za-z0-9α-ωΑ-Ω/×-]*)）", line.strip())
        if not entry or entry[2] in labels or entry[1] in labels.values():
            raise ValueError("术语每行填写一个唯一对应：- 中文名（缩写）")
        labels[entry[2]] = entry[1]
    if not labels:
        return

    ordered = sorted(labels, key=len, reverse=True)
    abbreviations = "|".join(map(re.escape, ordered))
    pairs = "|".join(
        re.escape(labels[short]) + r"[ \t]*[（(][ \t]*" + re.escape(short)
        + r"(?:[；;][^（）()\n]*)?[ \t]*[）)]"
        for short in ordered
    )
    literals = (
        r"(?m:^[ \t]{0,3}(?:`{3,}|~{3,})[^\n]*)|"
        r"`+[^`\n]+`+|\[\[result:[A-Za-z][A-Za-z0-9_.]*\||"
        r"\[\[(?:meta|period):[^\n]+?\]\]|\[\[(?:component|relation):|\[[^\]\n]+\]\([^\n]*?\)|https?://[^\s<>]+"
    )
    bare = re.compile(
        rf"(?<![A-Za-z0-9_.-])(?:{abbreviations})(?![A-Za-z0-9_α-ωΑ-Ω-]|\.[A-Za-z0-9_])"
    )
    identifier = r"[A-Za-z0-9α-ωΑ-Ω_][A-Za-z0-9α-ωΑ-Ω_.-]*"
    operand = r"[A-Za-z0-9α-ωΑ-Ω_\u3400-\u9fff][A-Za-z0-9α-ωΑ-Ω_.\u3400-\u9fff-]*"
    expression = rf"{operand}(?:[ \t]*[/×÷*+−][ \t]*{operand})+"
    qualified_alias = rf"[（(]{identifier}(?:[；;][^（）()\n]*)[）)]"
    token = re.compile(
        rf"(?P<literal>{literals})|(?P<pair>{pairs})|"
        rf"(?P<compound>{expression}|{qualified_alias})|{bare.pattern}"
    )
    seen = set()

    def require_defined(text, context, introduced=None):
        other_terms = "|".join(re.escape(short) for short in ordered
                               if short != introduced and not re.fullmatch(expression, short))
        if not other_terms:
            return
        pattern = re.compile(
            rf"(?<![A-Za-z0-9_.-])(?:{other_terms})(?![A-Za-z0-9_α-ωΑ-Ω-]|\.[A-Za-z0-9_])"
        )
        missing = list(dict.fromkeys(m[0] for m in pattern.finditer(text) if m[0] not in seen))
        if missing:
            raise ValueError(
                f"首次缩写 {', '.join(missing)} 位于{context}“{text}”中；"
                "请在自然叙述中先介绍全称与缩写，不能直接在组合内部插入全称"
            )

    def replace(match):
        text = match[0]
        if match["literal"]:
            return text
        if match["pair"]:
            alias = re.search(r"[（(]([^（）()\n]*)[）)]$", text)
            short, *qualifier = re.split(r"[；;]", alias[1].strip(), maxsplit=1)
            short = short.strip()
            if qualifier:
                require_defined(qualifier[0], "限定说明", introduced=short)
            suffix = f"（{qualifier[0]}）" if qualifier else ""
        elif match["compound"] and text not in labels:
            require_defined(text, "组合表达式")
            return text
        else:
            short, suffix = text, ""
        if re.fullmatch(expression, short):
            require_defined(short, "组合缩写", introduced=short)
            return short + suffix
        if short in seen:
            return short + suffix
        require_defined(labels[short], "术语名称", introduced=short)
        seen.add(short)
        if match["pair"] and qualifier:
            return f"{labels[short]}（{short}；{qualifier[0]}）"
        return f"{labels[short]}（{short}）"

    # Keep raw tree spans so fences, labels, markers and whitespace stay in place.
    # These are the same fenced and indented tree forms as summary_blocks().
    summary_parts, prose = [], []
    lines = result["summary"].splitlines(keepends=True)

    def flush_prose():
        if prose:
            summary_parts.append((False, token.sub(replace, "".join(prose))))
            prose.clear()

    i = 0
    while i < len(lines):
        line = lines[i].rstrip("\r\n")
        fence = re.fullmatch(r" {0,3}(`{3,}|~{3,})(?:(text|plaintext|tree)(?:[ \t]+([^\r\n]+?))?)?[ \t]*", line)
        if fence:
            flush_prose()
            start, marker = i, fence[1]
            i += 1
            while i < len(lines) and not re.fullmatch(
                    r" {0,3}" + re.escape(marker[0]) + "{" + str(len(marker)) + r",}[ \t]*",
                    lines[i].rstrip("\r\n")):
                i += 1
            if i == len(lines):
                raise ValueError("摘要代码树缺少结束围栏")
            summary_parts.append((True, "".join(lines[start:i + 1])))
        elif line.startswith("    "):
            flush_prose()
            start = i
            while i < len(lines) and (lines[i].startswith("    ") or not lines[i].strip()):
                i += 1
            summary_parts.append((True, "".join(lines[start:i])))
            continue
        else:
            prose.append(lines[i])
        i += 1
    flush_prose()

    result["definition_basis"] = token.sub(replace, result["definition_basis"])
    for period in result.get("questionnaire", {}).values():
        design = period["design"]
        if not re.search(r"(?:题意概括|未取得完整原题的原因)\s*[:：]", design):
            period["design"] = token.sub(replace, design)
        period["design_blocks"] = questionnaire_design_blocks(period["design"])
    for field in ("insight", "criteria_intro"):
        result[field] = token.sub(replace, result[field])
    for fields in result["criteria"].values():
        for field, text in fields.items():
            if field != "分类":
                fields[field] = token.sub(replace, text)
    result["references"] = token.sub(replace, result["references"])
    result["summary"] = "".join(token.sub(replace, text) if is_tree else text
                                for is_tree, text in summary_parts)


def read_copy(path, expected_vars=None, record=None, *, require_result_identity=False):
    text = Path(path).read_text(encoding="utf-8-sig")
    policy = resolve_display_policy(text, expected_vars, record)
    if expected_vars is None and policy["analysis_vars"]:
        expected_vars = policy["analysis_vars"]
    if re.search(r"<(?:div|span|section|style)\b", text, re.I):
        raise ValueError("文案.md 只能保存纯文案，不能含展示 HTML。")
    parts = sections(text, 2)
    required = ("摘要导读", "Criteria", "小book提示")
    for key in required:
        if not normalized(parts.get(key, "")):
            raise ValueError(f"文案缺少内容：{key}")
    criteria = {}
    for variable, body in sections(parts.get("Criteria", ""), 3).items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]*", variable):
            raise ValueError(f"Criteria 应按实际分析变量逐项列出：{variable}")
        fields = sections(body, 4)
        for field in REQUIRED_FIELDS:
            if not normalized(fields.get(field, "")):
                raise ValueError(f"Criteria/{variable}/{field} 缺失或没有内容")
        if any(field not in FIELDS for field in fields):
            raise ValueError(f"Criteria/{variable} 栏目应为：{', '.join(FIELDS)}")
        if list(fields) != [field for field in FIELDS if field in fields]:
            raise ValueError(f"Criteria/{variable} 栏目顺序不符合正式模板")
        if "注意点" in fields and not normalized(fields["注意点"]):
            raise ValueError(f"Criteria/{variable}/注意点 为空；无内容时省略栏目")
        criteria[variable] = fields
    if not criteria:
        raise ValueError("Criteria 没有按最终分析变量逐项填写")
    if expected_vars is not None and list(criteria) != list(expected_vars):
        raise ValueError(f"Criteria 变量或顺序不一致：文案={list(criteria)}，定义={list(expected_vars)}")
    if not policy["analysis_vars"]:
        policy = resolve_display_policy(text, list(criteria), record)
    insight = parts["小book提示"]
    parts["摘要导读"] = format_copy_categories(criteria, parts["摘要导读"])
    if normalized(insight) == NO_INSIGHT:
        insight = ""
    result = {"summary": parts["摘要导读"], "criteria": criteria,
              "criteria_intro": re.split(r"(?m)^### ", parts.get("Criteria", ""), maxsplit=1)[0].strip(),
              "insight": insight, "references": render_references(parts.get("参考资料说明", ""))}
    result["display_policy"] = policy
    result["definition_basis"] = parts.get("定义依据", "")
    result["summary_blocks"] = summary_blocks(result["summary"])
    plan = (record or {}).get("definition_plan", [])
    if record is not None:
        result["result_labels"] = {}
        result["result_labels_not_checked"] = list(policy["analysis_vars"])
    if require_result_identity:
        variables = policy["analysis_vars"]
        if not isinstance(plan, list) or not plan or any(not isinstance(item, dict) for item in plan):
            raise ValueError("首次生成须提供已确认的 definition_plan 和 display_name")
        if [item.get("analysis_var") for item in plan] != variables:
            raise ValueError("definition_plan 的变量及顺序须与最终变量清单一致")
        labels = [item.get("display_name") for item in plan]
        if any(not isinstance(label, str) or not label.strip() for label in labels):
            raise ValueError("definition_plan 每个最终变量都须填写已确认的 display_name")
        display_labels = [confirmed_result_label(item) or label.strip()
                          for item, label in zip(plan, labels)]
        label_groups = {}
        for item, label in zip(plan, display_labels):
            group = item.get("display_group")
            group = group.strip() if isinstance(group, str) else ""
            seen = label_groups.setdefault(label, set())
            if seen and (not group or "" in seen or group in seen):
                raise ValueError("definition_plan 的名称和单位须能在同一 display_group 内唯一区分最终结果；跨组重名须明确分组")
            seen.add(group)
    if require_result_identity or any("display_name" in item for item in plan) or any(
            'data-tree-variable=' in block.get("role_html", "") for block in result["summary_blocks"]):
        from definition_display import result_specs
        specs, missing_facts = result_specs(record)
        result["result_facts_not_checked"] = missing_facts
        result["result_labels"] = {}
        result["result_labels_not_checked"] = []
        for variable in policy["analysis_vars"]:
            label = confirmed_result_label(specs.get(variable, {}))
            if label is None:
                result["result_labels_not_checked"].append(variable)
            else:
                result["result_labels"][variable] = label
        result["result_order_check"] = check_tree_result_order(
            result["summary"], policy["analysis_vars"],
            {item.get("analysis_var", item.get("analysis_variable")): item.get("display_name") for item in plan},
            require_explicit=require_result_identity,
            tree_omission_reason=(record or {}).get("tree_omission_reason"), result_spec=specs)
    if "问卷" in parts:
        result["questionnaire"] = read_questionnaire_copy(parts["问卷"])
    if parts.get("术语"):
        # Validate the plan's full result names before projecting reader-facing text.
        result["canonical_summary"] = result["summary"]
        format_copy_abbreviations(result, parts["术语"])
        result["summary_blocks"] = summary_blocks(result["summary"])
    result["criteria_blocks"] = {
        variable: {field: criteria_blocks(text, number_cell_items=field == "定义逻辑")
                   for field, text in fields.items()}
        for variable, fields in criteria.items()
    }
    return result


def read_questionnaire_copy(text):
    top = sections(text, 3)
    # A module contains fourth-level periods, not fourth-level design/questions.
    nested = [bool(re.search(r"(?m)^##### 问卷设计(?:变化)?\s*$", body)) for body in top.values()]
    if any(nested):
        if not all(nested):
            raise ValueError("问卷不能混用题组内时期与全局时期结构")
        result = {}
        for module, body in top.items():
            if re.split(r"(?m)^#### ", body, maxsplit=1)[0].strip():
                raise ValueError("题组说明应写在对应时期的问卷设计中：" + module)
            module_key = re.sub(r"[^A-Za-z0-9\u3400-\u9fff]+", "_", module).strip("_")
            if not module_key:
                raise ValueError("问卷题组名称为空")
            lowered = re.sub(r"(?m)^(#{4,6})(?= )", lambda m: m[0][1:], body)
            for key, period in read_questionnaire_copy(lowered).items():
                combined = module_key + "__" + key
                if combined in result:
                    raise ValueError("问卷题组和时期标识重复：" + combined)
                period["module"] = module
                result[combined] = period
        return result
    periods = {}
    for label, body in sections(text, 3).items():
        # Explicit colon titles distinguish multiple legal modules in one Wave.
        key_pattern = r"[^A-Za-z0-9\u3400-\u9fff]+" if re.search(r"[:：]", label) else r"[^A-Za-z0-9]+"
        period = re.sub(key_pattern, "_", label).strip("_")
        if not period or period in periods:
            raise ValueError("问卷时期标识为空或重复：" + label)
        # Read the authored heading as a title, separately from its body.
        heading = re.match(r"\A(?:####[ \t]+|\*\*)?(问卷设计变化|问卷设计)(?:\*\*)?[ \t]*(?:\n|$)", body.strip())
        design_title = heading.group(1) if heading else "问卷设计"
        # Unheaded legacy copy keeps its former default; new copy supplies a heading.
        questionnaire_body = body.strip()[heading.end():].lstrip() if heading else body
        design = re.split(r"(?m)^#### ", questionnaire_body, maxsplit=1)[0].strip()
        if not normalized(design):
            raise ValueError("问卷缺少时期设计说明：" + label)
        questions = []
        question_blocks = []
        for title, content in sections(questionnaire_body, 4).items():
            grouped = sections(content, 5)
            if grouped or title.endswith(("上游问题", "原始问题")):
                if not grouped or re.split(r"(?m)^##### ", content, maxsplit=1)[0].strip():
                    raise ValueError("题目分组下须用五级标题逐题展示：" + title)
                question_blocks.extend((qid, body, title) for qid, body in grouped.items())
            else:
                question_blocks.append((title, content, ""))
        for question_id, content, group in question_blocks:
            question_identifiers(question_id)  # Validate explicit alias scopes before comparison.
            question = {"id": question_id, "text": "", "condition": "", "options": [], "instructions": []}
            flows = []

            def preserve_flow(match):
                flows.append(match[1])
                return f"\n\x00flow:{len(flows) - 1}\x00\n"

            content = re.sub(r"(?ms)^```(?:text)?[ \t]*\n(.*?)\n```[ \t]*$", preserve_flow, content)
            if flows:
                question["flows"] = flows
            if group:
                question["group"] = group
            text_lines = []
            body = []
            blocks = criteria_blocks(content, context="问卷")
            for block in blocks:
                if block["type"] == "table":
                    body.append(block)
                    continue
                line = block["text"]
                flow = re.fullmatch(r"\x00flow:([0-9]+)\x00", line)
                if flow:
                    body.append({"type": "flow", "text": flows[int(flow[1])]})
                    continue
                if line.startswith("适用对象："):
                    if question["condition"]:
                        raise ValueError("重复的题目适用对象：" + question_id)
                    question["condition"] = line.removeprefix("适用对象：").strip()
                    body.append({"type": "condition", "text": question["condition"]})
                elif line.startswith(("各个时期的变量名：", "对应数据变量：", "原问卷变量名题号：")):
                    question.setdefault("notes", []).append(line)
                    body.append({"type": "note", "text": line})
                elif line.startswith("跳题说明："):
                    question["instructions"].append(line.removeprefix("跳题说明：").strip())
                    body.append({"type": "instruction", "text": question["instructions"][-1]})
                elif line.startswith("共同跳题（"):
                    question["instructions"].append(line)
                    body.append({"type": "instruction", "text": line})
                elif (re.search(r"(?:选项|跳题规则)与\s*[A-Za-z0-9_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*\s*相同。", re.sub(r"`([^`]+)`", r"\1", line))
                      or re.search(r"的选项设置相同，(?:(?:该范围内的后续题目|下列题目)不再逐一展开选项|后续题目仅列有跳转的选项)。", line)):
                    question["instructions"].append(line)
                    body.append({"type": "instruction", "text": line})
                elif line.startswith("- "):
                    option = re.split(r"\s*(?:→|->)\s*", line[2:], maxsplit=1)
                    question["options"].append({"text": option[0], "jump": "→ " + option[1] if len(option) > 1 else ""})
                    body.append({"type": "option", **question["options"][-1]})
                else:
                    text_lines.append(line)
                    if body and body[-1]["type"] == "question":
                        body[-1]["text"] += "\n" + line
                    else:
                        body.append({"type": "question", "text": line})
            question["text"] = "\n".join(text_lines)
            if any(block["type"] == "table" for block in body):
                question["body"] = body
            if not question["text"]:
                raise ValueError("问卷缺少完整题文：" + question_id)
            questions.append(question)
        summary_only = all(re.search(r"(?m)^" + marker + r"[：:][ \t]*\S", design)
                           for marker in ("题意概括", "未取得完整原题的原因"))
        if not questions and not summary_only:
            raise ValueError("问卷缺少题目：" + label)
        ids = [q["id"] for q in questions]
        if len(ids) != len(set(ids)):
            raise ValueError("本时期题号重复：" + label)
        for question in questions:
            referenced_jump_options(question["id"], [(q["id"], q["options"], "\n".join(q["instructions"])) for q in questions])
            referenced = referenced_options("\n".join(question["instructions"]), question["id"],
                [(q["id"], [o["text"] for o in q["options"]], "\n".join(q["instructions"])) for q in questions])
            if referenced and question["options"]:
                validate_shared_option_rows(referenced, question["options"])
            shared_text = design + "\n" + "\n".join(s for q in questions for s in q["instructions"] if s.startswith("共同跳题（"))
            shared_options, _ = shared_question_info(shared_text, question["id"], ids)
            if shared_options and question["options"]:
                raise ValueError("共同选项与单题选项重复：" + question["id"])
        periods[period] = {"label": label, "design_title": design_title, "design": design, "design_blocks": questionnaire_design_blocks(design), "questions": questions}
    if not periods:
        raise ValueError("问卷没有时期内容")
    return periods


def questionnaire_text(period):
    parts = [period["label"], period.get("design_title", "问卷设计")]
    for block in period.get("design_blocks", questionnaire_design_blocks(period["design"])):
        if block["type"] == "table":
            parts.extend(["\t".join(block["header"]), *["\t".join(row) for row in block["rows"]]])
        else:
            parts.append(block["text"])
    if period.get("module"):
        parts.insert(0, period["module"])
    previous_group = None
    for question in period["questions"]:
        group = question.get("group")
        if group and group != previous_group:
            parts.append(group)
        previous_group = group
        if "body" in question:
            parts.append(question["id"])
            for block in question["body"]:
                if block["type"] == "table":
                    parts.extend(["\t".join(block["header"]), *["\t".join(row) for row in block["rows"]]])
                elif block["type"] == "condition":
                    parts.append("（" + block["text"] + "）")
                else:
                    parts.append(block["text"] + block.get("jump", ""))
            continue
        parts.extend([question["id"], question["text"]])
        parts.extend(question.get("notes", []))
        if question["condition"]:
            parts.append("（" + question["condition"] + "）")
        parts.extend(option["text"] + option["jump"] for option in question["options"])
        parts.extend(question["instructions"])
        parts.extend(question.get("flows", []))
    return "\n".join(parts)


def questionnaire_tables(questionnaire):
    """Keep cell boundaries and question ownership in addition to visible text."""
    tables = []
    for period, value in questionnaire.items():
        for block in value.get("design_blocks", questionnaire_design_blocks(value["design"])):
            if block["type"] == "table":
                tables.append({"period": period, "question_id": None,
                               "header": [normalized(cell) for cell in block["header"]],
                               "rows": [[normalized(cell) for cell in row] for row in block["rows"]]})
        for question in value["questions"]:
            for block in question.get("body", []):
                if block["type"] == "table":
                    tables.append({"period": period, "question_id": question["id"],
                                   "header": [normalized(cell) for cell in block["header"]],
                                   "rows": [[normalized(cell) for cell in row] for row in block["rows"]]})
    return tables


def rendered_questionnaire_tables(markup):
    tables = []
    for period in Document(markup).root.find(lambda e: bool(e.attrs.get("data-raw-source-period"))):
        question_id = None
        design_tables = {id(table) for note in period.find(lambda e: e.attrs.get("data-summary-period-note") == "true")
                         for table in note.find(lambda e: e.attrs.get("data-questionnaire-table") == "true")}
        for element in period.find(lambda e: e.attrs.get("data-summary-question-id") == "true" or
                                   e.attrs.get("data-questionnaire-table") == "true"):
            if element.attrs.get("data-summary-question-id") == "true":
                question_id = element.text().strip()
                continue
            is_design = id(element) in design_tables
            if is_design:
                if element.tag != "table" or element.attrs.get("data-questionnaire-design-table") != "true" or element.attrs.get("data-questionnaire-question-id"):
                    raise ValueError("问卷设计表格归属不正确")
                owner = None
            else:
                if (element.tag != "table" or not question_id or
                    element.attrs.get("data-questionnaire-design-table") == "true" or
                    element.attrs.get("data-questionnaire-question-id") != question_id):
                    raise ValueError("问卷表格缺少所属题目或被移入其他题目")
                owner = question_id
            rows = list(element.find(lambda e: e.tag == "tr"))
            cells = lambda row: [child for child in row.children if isinstance(child, Element) and child.tag in {"th", "td"}]
            if not rows or not cells(rows[0]) or any(cell.tag != "th" for cell in cells(rows[0])):
                raise ValueError("问卷表格缺少结构化表头")
            header = [normalized(cell.text()) for cell in cells(rows[0])]
            data = []
            for row in rows[1:]:
                row_cells = cells(row)
                if len(row_cells) != len(header) or any(cell.tag != "td" for cell in row_cells):
                    raise ValueError("问卷表格数据行与表头列数不同")
                data.append([normalized(cell.text()) for cell in row_cells])
            tables.append({"period": period.attrs["data-raw-source-period"], "question_id": owner,
                           "header": header, "rows": data})
    return tables


def questionnaire_content(markup):
    root = Document(markup).root
    for module in root.find(lambda e: e.tag == "div" and bool(e.attrs.get("data-questionnaire-module"))):
        headings = list(module.find(lambda e: e.attrs.get("data-questionnaire-module-title") == "true"))
        if len(headings) != 1 or headings[0].text() != module.attrs["data-questionnaire-module"]:
            raise ValueError("问卷题组标题缺失或与分组不一致")
        for period in module.find(lambda e: bool(e.attrs.get("data-raw-source-period"))):
            if period.attrs.get("data-questionnaire-module") != module.attrs["data-questionnaire-module"]:
                raise ValueError("问卷时期放入了错误题组")
    periods = {}
    for element in root.find(lambda e: bool(e.attrs.get("data-raw-source-period"))):
        key = element.attrs["data-raw-source-period"]
        if key in periods:
            raise ValueError("成品有重复的问卷时期：" + key)
        prefix = element.attrs.get("data-questionnaire-module", "")
        periods[key] = (prefix + "\n" if prefix else "") + element.text()
    return periods


def require_equal(expected, actual, location):
    left, right = normalized(expected), normalized(actual)
    if left != right:
        pos = next((i for i, pair in enumerate(zip(left, right)) if pair[0] != pair[1]), min(len(left), len(right)))
        raise ValueError(f"{location} 与文案不一致（字符 {pos}）：文案={left[max(0,pos-15):pos+65]!r}；成品={right[max(0,pos-15):pos+65]!r}")


def criteria_cell_text(element):
    if element.tag == "br":
        return "<br>"
    return "".join(
        child.replace("<br>", "&lt;br&gt;") if isinstance(child, str) else criteria_cell_text(child)
        for child in element.children
    )


def criteria_fields(markup):
    root = Document(markup).root if isinstance(markup, str) else markup
    fields = {}
    current = None
    accounted = []
    for element in root.find(lambda e: e.attrs.get("data-criteria-heading") == "true" or e.attrs.get("data-criteria-item") == "true" or e.attrs.get("data-criteria-context") == "true"):
        if element.attrs.get("data-criteria-heading") == "true":
            current = element.text().strip()
            if current in fields:
                raise ValueError(f"Criteria 重复栏目：{current}")
            fields[current] = ""
            accounted.append(element.text())
        elif current:
            tables = list(element.find(lambda e: e.attrs.get("data-criteria-table") == "true"))
            if tables:
                if len(tables) != 1 or normalized(element.text()) != normalized(tables[0].text()):
                    raise ValueError("Criteria 表格包含未归入单元格的文字")
                rows = []
                accounted_cells = []
                header = None
                input_col = unit_col = None
                pending = 0
                span_value = span_unit = None
                for row in tables[0].find(lambda e: e.tag == "tr"):
                    elements = [c for c in row.children if isinstance(c, Element) and c.tag in {"th", "td"}]
                    expected_tag = "th" if not rows else "td"
                    if not elements or any(c.tag != expected_tag for c in elements):
                        raise ValueError("Criteria 表格的表头或数据行结构不正确")
                    accounted_cells.extend(c.text() for c in elements)
                    if any("colspan" in c.attrs for c in elements):
                        raise ValueError("Criteria 表格不支持 colspan")
                    if header is None:
                        if any("rowspan" in c.attrs for c in elements):
                            raise ValueError("Criteria 表头不支持 rowspan")
                        header = [criteria_cell_text(c) for c in elements]
                        if header.count("官方原始变量") == 1:
                            if header.count("输入（单位）") == 1:
                                input_col = header.index("输入（单位）")
                            elif header.count("输入") == 1 and header.count("单位") == 1:
                                input_col, unit_col = header.index("输入"), header.index("单位")
                        cells = header[:]
                    else:
                        cells = []
                        active_span = pending > 0
                        if active_span:
                            pending -= 1
                        for c in elements:
                            if active_span and len(cells) == input_col:
                                cells.append(span_value)
                            col = len(cells)
                            value = criteria_cell_text(c)
                            if "rowspan" in c.attrs:
                                raw_span = c.attrs["rowspan"] or ""
                                if (col != input_col or active_span or not re.fullmatch(r"[2-9][0-9]*|1[0-9]+", raw_span)
                                        or not value.strip()):
                                    raise ValueError("Criteria 表格 rowspan 不合法")
                                pending = int(raw_span) - 1
                                span_value = value
                            cells.append(value)
                        if active_span and len(cells) == input_col:
                            cells.append(span_value)
                        if len(cells) != len(header):
                            raise ValueError("Criteria 表格数据行列数不正确")
                        if unit_col is not None:
                            if active_span and cells[unit_col] != span_unit:
                                raise ValueError("Criteria 来源表合并的单位不一致")
                            if not active_span and pending:
                                span_unit = cells[unit_col]
                    cells = [c.replace("|", r"\|") for c in cells]
                    rows.append("| " + " | ".join(cells) + " |")
                if pending:
                    raise ValueError("Criteria 表格 rowspan 超出数据行")
                if normalized(tables[0].text()) != normalized("".join(accounted_cells)):
                    raise ValueError("Criteria 表格包含未归入单元格的文字")
                if not rows:
                    raise ValueError("Criteria 表格缺少表头")
                count = len(table_cells(rows[0]))
                rows.insert(1, "| " + " | ".join(["---"] * count) + " |")
                fields[current] += "\n".join(rows) + "\n\n"
            else:
                fields[current] += element.text() + "\n"
            accounted.append(element.text())
    if normalized(root.text()) != normalized("".join(accounted)):
        raise ValueError("Criteria 存在未归入栏目或重复提取的可见文字")
    return fields


def tree_result_bindings(markup):
    return [(e.attrs.get("data-tree-variable"), e.text()) for e in Document(markup).root.find(
        lambda e: e.attrs.get("data-tree-role") == "result")]


def compare_content(copy, actual, *, source=False):
    blocks = summary_blocks(copy["summary"])
    expected_trees = [b["text"] for b in blocks if b["type"] == "code_tree"]
    actual_trees = rendered_summary_trees(actual.get("summary", "")) if source else actual.get("summary_trees", [])
    # Raw copy comparisons are useful before rendering; publication and R source
    # comparisons always supply rendered trees and check their exact structure.
    if not source and "summary_blocks" in actual and "summary_trees" not in actual:
        actual_trees = [b["text"] for b in summary_blocks(actual["summary"]) if b["type"] == "code_tree"]
    if expected_trees != actual_trees:
        raise ValueError("summary 代码树的节点、顺序、换行或缩进与文案不一致")
    expected_bindings = tree_result_bindings("".join(b.get("role_html", "") for b in blocks))
    if any(v is not None for v, _ in expected_bindings):
        bindings = tree_result_bindings(actual.get("summary", "")) if source else actual.get("tree_result_bindings")
        if not source and "summary_blocks" in actual and "summary_trees" not in actual:
            bindings = tree_result_bindings("".join(b.get("role_html", "") for b in summary_blocks(actual["summary"])))
        if bindings != expected_bindings:
            raise ValueError("summary 关系树变量身份对应与文案不一致")
    for field in ("summary", "insight", "references", "criteria_intro", "definition_basis"):
        value = actual.get(field, "")
        if source:
            value = visible_markup(value)
        expected = "\n\n".join(b["text"] for b in blocks) if field == "summary" else copy.get(field, "")
        if field == "references":
            # Compare material content and order, not generator-owned numbering.
            if [normalized(x) for x in reference_items(expected)] != [normalized(x) for x in reference_items(value)]:
                raise ValueError("references 内容或条目顺序与文案不一致")
            continue
        if field == "insight":
            value = insight_markup_content(actual.get(field, ""), expected)
            value = "\n\n".join(insight_items(value))
            expected = "\n\n".join(insight_items(expected))
        if field == "summary" and not source and "summary_blocks" in actual and "summary_trees" not in actual:
            value = "\n\n".join(b["text"] for b in summary_blocks(value))
        if field == "summary":
            expected, value = summary_number_tokens(expected), summary_number_tokens(value)
        require_equal(expected, value, field)
    actual_criteria = actual.get("criteria", {})
    if list(copy["criteria"]) != list(actual_criteria):
        raise ValueError("生成内容的 Criteria 变量或顺序与文案不一致")
    for variable, fields in copy["criteria"].items():
        rendered = actual_criteria[variable]
        if isinstance(rendered, str):
            rendered = criteria_fields(rendered)
        if list(fields) != list(rendered):
            raise ValueError(f"Criteria/{variable} 栏目丢失或增加：应为{list(fields)}，实际{list(rendered)}")
        for field, text in fields.items():
            expected = criteria_comparable(text, number_cell_items=field == "定义逻辑")
            if expected != criteria_comparable(rendered[field]):
                raise ValueError(f"Criteria/{variable}/{field} 的正文或表格单元格与文案不一致")
    if "questionnaire" in copy:
        rendered = actual.get("questionnaire", {})
        if isinstance(rendered, str):
            actual_tables = rendered_questionnaire_tables(rendered)
        elif "questionnaire_tables" in actual:
            actual_tables = actual["questionnaire_tables"]
        else:
            actual_tables = questionnaire_tables(rendered)
        if questionnaire_tables(copy["questionnaire"]) != actual_tables:
            raise ValueError("问卷表格的所属时期、题目、顺序或单元格与文案不一致")
        if isinstance(rendered, str):
            rendered = questionnaire_content(rendered)
        if list(copy["questionnaire"]) != list(rendered):
            raise ValueError("问卷的时期或顺序与文案不一致")
        for period, value in copy["questionnaire"].items():
            actual_text = questionnaire_text(rendered[period]) if isinstance(rendered[period], dict) else rendered[period]
            require_equal(questionnaire_text(value), actual_text, "问卷/" + period)
        expected_flows = [flow for p in copy["questionnaire"].values() for q in p["questions"] for flow in q.get("flows", [])]
        if isinstance(actual.get("questionnaire"), str):
            actual_flows = [e.text() for e in Document(actual["questionnaire"]).root.find(lambda e: e.attrs.get("data-questionnaire-flow") == "true")]
            if expected_flows != actual_flows:
                raise ValueError("问卷流程图的内容、顺序或缩进与文案不一致")
        elif "questionnaire_flows" in actual and expected_flows != actual["questionnaire_flows"]:
            raise ValueError("问卷流程图的内容、顺序或缩进与文案不一致")
    policy = copy.get("display_policy", {})
    criteria_check = "criteria"
    checked = ["summary", criteria_check, "insight", "references", "criteria_intro", "definition_basis"]
    if copy.get("questionnaire"):
        checked.append("questionnaire")
    if any(block["type"] == "code_tree" for block in copy.get("summary_blocks", [])):
        checked.append("tree_content_and_bindings")
    return {"ok": True, "variables": policy.get("analysis_vars", list(copy["criteria"])),
            "checked": checked, "scope": "copy_to_generated_content_equality", "writing_quality": "not_assessed"}


def note_content(text, *, compact_module=False):
    text = re.sub(r"(?ms)^```.*?^```\s*$", "", text)
    parts = sections(text, 2)
    summary = parts.get("摘要导读", "")
    summary = re.split(r'<div\s+class="raw-source-structure"|<div\s+data-questionnaire-module=|<!-- summary-insight-card:start -->|<div\s+class="raw-source-link"', summary, maxsplit=1)[0]
    root = Document(text).root
    insight = list(root.find(lambda e: e.attrs.get("data-summary-insight-body") == "true"))
    if len(insight) > 1:
        raise ValueError("成品有重复的小book提示卡")
    tables = list(root.find(lambda e: e.tag == "table" and any(c.tag == "tr" and "".join(t.text() for t in c.children if isinstance(t, Element) and t.tag == "th") == "DefinitionCriteriadetail" for c in e.children if isinstance(c, Element))))
    if len(tables) != 1:
        raise ValueError("成品必须有一份 Definition / Criteria / detail 定义表")
    criteria = {}
    for row in tables[0].children if tables else []:
        if not isinstance(row, Element) or row.tag != "tr":
            continue
        cells = [c for c in row.children if isinstance(c, Element) and c.tag == "td"]
        if not cells:
            continue
        if len(cells) != 3:
            raise ValueError("成品定义表的列数不正确")
        variable = cells[0].text().strip()
        if variable in criteria:
            raise ValueError(f"成品定义表重复变量：{variable}")
        criteria[variable] = criteria_fields(cells[1])
    references = parts.get("参考资料说明", "")
    basis = parts.get("定义依据", "").split("<!-- definition-basis:end -->", 1)[0].strip()
    # Generated detail HTML is not part of the reference prose.
    references = re.split(r"<style\b|<table\b", references, maxsplit=1, flags=re.I)[0]
    intros = list(root.find(lambda e: e.attrs.get("data-criteria-intro") == "true"))
    if len(intros) > 1:
        raise ValueError("成品有重复的Criteria共同说明")
    return {"summary": visible_markup(summary), "criteria": criteria, "definition_basis": visible_markup(basis),
            "criteria_intro": intros[0].text() if intros else "",
            "summary_trees": rendered_summary_trees(summary),
            "tree_result_bindings": tree_result_bindings(summary),
            "questionnaire_tables": rendered_questionnaire_tables(text),
            "questionnaire_flows": [e.text() for e in root.find(lambda e: e.attrs.get("data-questionnaire-flow") == "true")],
            "insight": "\n\n".join(e.text() for e in insight[0].find(
                lambda e: "summary-insight-text" in e.attrs.get("class", "").split()))
                if insight and list(insight[0].find(lambda e: e.attrs.get("data-summary-insight-paragraph") == "true"))
                else insight[0].text() if insight else "", "references": visible_markup(references),
            "questionnaire": questionnaire_content(text)}


def codebook_variables(codebook_path, expected=None):
    from check_definition_output import read_xlsx_rows
    rows = read_xlsx_rows(Path(codebook_path))
    column = rows[0].index("Variable")
    actual = [str(row[column]) for row in rows[1:]]
    if expected is not None and list(expected) != actual:
        raise ValueError("analysis_vars 与实际分析字典不一致")
    return actual


def validate_note(copy_path, note_path, codebook_path=None, record=None, analysis_vars=None):
    expected = analysis_vars
    if codebook_path:
        actual = codebook_variables(codebook_path, expected)
        expected = actual
    copy = read_copy(copy_path, expected, record)
    if expected is not None or (record or {}).get("approved_analysis_vars"):
        validate_summary_numbers(copy["summary"], len(copy["display_policy"]["analysis_vars"]))
    text = Path(note_path).read_text(encoding="utf-8-sig")
    insight_markup_content(text, copy["insight"])
    result = compare_content(copy, note_content(text, compact_module=copy["display_policy"]["compact_module"]))
    errors = summary_markup_errors(copy["summary"])
    if errors:
        raise ValueError("；".join(errors))
    summary = sections(text, 2).get("摘要导读", "")
    opening = re.split(r'<div\s+class="raw-source-structure"|<div\s+data-questionnaire-module=|<!-- summary-insight-card:start -->|<div\s+class="raw-source-link"', summary, maxsplit=1)[0]
    validate_summary_marks(copy["summary"], opening)
    return result


def validate_summary_marks(summary, rendered):
    summary = summary_prose(summary)
    expected = [("count" if re.fullmatch(r"[0-9]+", value) else "concept", value)
                for value in re.findall(r"\*\*([^*\n]+)\*\*", summary)]
    actual = []
    for element in Document(rendered).root.find(lambda e: e.attrs.get("data-summary-concept") == "true" or e.attrs.get("data-summary-count") == "true"):
        kind = "count" if element.attrs.get("data-summary-count") == "true" else "concept"
        actual.append((kind, element.text()))
    if expected != actual:
        raise ValueError(f"摘要语义标记与文案不一致：expected={expected!r}, actual={actual!r}")


def uncoded_jump_descriptions(item, expected_jumps, rows, when):
    """Match only the answer row. Upstream instructions may contain the same label."""
    triggers = {normalized(jump["when"]) for jump in expected_jumps
                if item["skip_logic"][jump["source_index"]]["kind"] == "option_skip"}
    if {normalized(row["text"]) for row in rows if row["jump"]} != triggers:
        return []
    return [row["jump"] for row in rows if normalized(row["text"]) == normalized(when)]


def questionnaire_copy_errors(copy, record):
    """Check all source/copy differences before R generation, without editing either."""
    # Use the publication check's normalization, not a looser early-stage rule.
    from check_definition_readability import normalized_evidence_text, normalized_period

    if record.get("schema_version", 0) < 6:
        return []
    # Keep authored headings/notes intact for rendering. Only the checking view
    # uses the same scoped identities formerly carried by long headings.
    from copy import deepcopy
    copy = deepcopy(copy)
    for block in copy.get("questionnaire", {}).values():
        for question in block["questions"]:
            question["display_id"] = question["id"]
            question["id"] = question_identity(question["id"], question.get("notes", []))
    evidence = record.get("questionnaire_evidence")
    if not isinstance(evidence, list):
        return ["questionnaire_evidence must be a list"]
    validate_display_titles(evidence)
    periods = {}
    for period in copy.get("questionnaire", {}).values():
        for key in period_keys(period["label"], [x.get("period", "") for x in record.get("questionnaire_coverage", []) if x.get("status") != "not_applicable"]):
            periods.setdefault(key, []).append(period)
    errors = []
    displayed_evidence = [item for item in evidence if item.get("display_required", True) is not False]
    for block in copy.get("questionnaire", {}).values():
        errors.extend(unverified_question_periods(block["label"], [q["id"] for q in block["questions"]],
                                                 displayed_evidence, block.get("module", ""),
                                                 [x.get("period", "") for x in record.get("questionnaire_coverage", []) if x.get("status") != "not_applicable"]))
        try:
            validate_following_option_evidence(block["label"], block.get("module", ""),
                [(q["display_id"], [o["text"] for o in q["options"]], "\n".join(q["instructions"])) for q in block["questions"]],
                displayed_evidence, [x.get("period", "") for x in record.get("questionnaire_coverage", []) if x.get("status") != "not_applicable"],
                identities={q["display_id"]: q["id"] for q in block["questions"]})
        except ValueError as error:
            errors.append(str(error))
    cross_periods = [(p["label"], [(q["id"], [o["text"] for o in q["options"]]) for q in p["questions"]], p["design"], p.get("module", ""))
                     for p in copy.get("questionnaire", {}).values()]
    for item in evidence:
        question_id = str(item.get("question_id", ""))
        try:
            if not requires_questionnaire_display(item):
                continue
            if is_plain_paraphrase(item):
                validate_paraphrase(item)
            if is_plain_paraphrase(item) and (item.get("display") or {}).get("presentation") != "question":
                validate_paraphrase_display(item, list(copy.get("questionnaire", {}).values()), normalized_evidence_text, displayed_evidence)
                continue
            display_text, display_instructions = display_question(item, record)
            expected_options, expected_jumps = display_answers(item, record)
        except ValueError as error:
            errors.append(str(error))
            continue
        text = normalized_evidence_text(display_text)
        if not (question_id or item.get("question_variable")) or not text or not isinstance(item.get("periods"), list):
            errors.append(f"{question_id or '?'}: missing question id or variable/text/periods")
            continue
        for period in item["periods"]:
            label = f"{period}/{question_id}"
            matches = [p for p in periods.get(normalized_period(period), [])
                       if any(question_matches(q["id"], question_id, period, item) for q in p["questions"])
                       and (not item.get("questionnaire_module") or p.get("module") == item["questionnaire_module"])]
            if len(matches) != 1:
                errors.append(f"{label}: expected one questionnaire period")
                continue
            questions = [q for q in matches[0]["questions"] if question_matches(q["id"], question_id, period, item)]
            if len(questions) != 1:
                errors.append(f"{label}: expected one question")
                continue
            question = questions[0]
            ordered_questions = matches[0]["questions"]
            question_index = ordered_questions.index(question)
            next_identifier = ordered_questions[question_index + 1]["id"] if question_index + 1 < len(ordered_questions) else None
            validate_display_sequence(item, next_identifier, period, displayed_evidence)
            if text not in normalized_evidence_text(question["text"]):
                errors.append(f"{label}: incomplete or different question text")
            if text in normalized_evidence_text(matches[0]["design"]):
                errors.append(f"{label}: question duplicated in design note")
            table_text = " ".join(cell for block in question.get("body", []) if block["type"] == "table"
                                  for row in [block["header"], *block["rows"]] for cell in row)
            visible = normalized_evidence_text(question["text"] + " " + question["condition"] + " " + matches[0]["design"] + " " + " ".join(question["instructions"]) + " " + table_text)
            for instruction in display_instructions:
                if normalized_evidence_text(instruction) not in visible:
                    errors.append(f"{label}: missing display instruction")
            options = question["options"]
            inherited_jumps = referenced_jump_options(question["display_id"],
                [(q["display_id"], q["options"], "\n".join(q["instructions"])) for q in matches[0]["questions"]])
            shared_text = matches[0]["design"] + "\n" + "\n".join(s for q in matches[0]["questions"] for s in q["instructions"] if s.startswith("共同跳题（"))
            shared_options, shared_routes = shared_question_info(shared_text, question["display_id"])
            referenced = referenced_options("\n".join(question["instructions"]), question["display_id"],
                [(q["display_id"], [o["text"] for o in q["options"]], "\n".join(q["instructions"])) for q in matches[0]["questions"]])
            option_text = shared_options or original_options(referenced or [o["text"] for o in options], matches[0]["design"] + "\n" + question["text"], period)
            try:
                cross_options = cross_period_options(question["text"] + "\n" + "\n".join(question["instructions"]),
                                                     matches[0]["label"], question_id,
                                                     [p[:3] for p in cross_periods if p[3] == matches[0].get("module", "")])
            except ValueError as error:
                errors.append(f"{label}: {error}")
                continue
            if "uncoded_options" in item and (cross_options or shared_options):
                errors.append(f"{label}: uncoded_options does not support shared or cross-period references")
                continue
            if "uncoded_options" in item and referenced:
                try:
                    validate_uncoded_reference(item, record, period, question["display_id"],
                        [(q["display_id"], [o["text"] for o in q["options"]], "\n".join(q["instructions"]))
                         for q in matches[0]["questions"]])
                except ValueError as error:
                    errors.append(f"{label}: {error}")
                    continue
            if cross_options:
                if options or referenced or shared_options:
                    errors.append(f"{label}: cross-period options repeated or ambiguous")
                    continue
                option_text = cross_options
            if item.get("response_type") == "closed_options":
                expected = [normalized(value) for value in original_option_comparison(item, expected_options)]
                if [normalized(o) for o in option_text] != expected:
                    errors.append(f"{label}: option values/labels/order differ; expected={expected!r}; actual={[normalized(o['text']) for o in options]!r}")
            for jump in expected_jumps:
                # Legends may restore source codes to label-only rendered rows.
                rows = options if referenced else [{"text": raw, "jump": option["jump"]} for option, raw in zip(options, option_text)]
                descriptions = jump_descriptions(jump["when"], rows, question["instructions"])
                descriptions += [r["destination"] for r in shared_routes if rendered_when_matches(jump["when"], r["when"])]
                descriptions += jump_descriptions(jump["when"], inherited_jumps, [])
                if "uncoded_options" in item and item["skip_logic"][jump["source_index"]]["kind"] == "option_skip":
                    descriptions = uncoded_jump_descriptions(item, expected_jumps, rows, jump["when"])
                destination = display_route_destination(jump["destination"], item, record, period)
                if not any(route_matches(destination, s, period,
                                         allow_topic_exit=jump.get('presentation') == 'topic_exit',
                                         uncoded_when=jump["when"] if "uncoded_options" in item else None)
                           for s in descriptions):
                    errors.append(f"{label}: route differs: {jump['when']} -> {jump['destination']}")
    return errors


def summary_markup_errors(summary):
    summary = summary_prose(summary)
    marks = re.findall(r"\*\*([^*\n]+)\*\*", summary)
    errors = []
    if not any(not re.fullmatch(r"\d+(?:\.\d+)?", mark.strip()) for mark in marks):
        errors.append("摘要结果名称缺少语义标记：按文案模板用 **名称** 标记实际结果或共享维度；数量标记不能代替结果名称。")
    if summary.count("**") % 2:
        errors.append("摘要语义标记必须成对。")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--copy", required=True)
    parser.add_argument("--record")
    parser.add_argument("--process-dir", help="Save the submitted complete draft before checking; requires an active copy stage")
    parser.add_argument("--source-json")
    parser.add_argument("--note")
    parser.add_argument("--analysis-codebook")
    parser.add_argument("--analysis-vars", help="Comma-separated actual final result names, in output order")
    parser.add_argument("--require-result-identity", action="store_true",
                        help="Require the current result plan and explicit tree bindings before generation.")
    parser.add_argument("--export")
    args = parser.parse_args()
    try:
        if args.process_dir:
            from writing_evidence import capture_before_check
            capture_before_check(args.process_dir, args.copy)
        expected = args.analysis_vars.split(",") if args.analysis_vars is not None else None
        record = None
        if args.record:
            record = json.loads(Path(args.record).read_text(encoding="utf-8-sig"))
        if args.analysis_codebook:
            expected = codebook_variables(args.analysis_codebook, expected)
        require_identity = args.require_result_identity
        if args.process_dir:
            report = json.loads((Path(args.process_dir) / "execution_report.json").read_text(encoding="utf-8-sig"))
            require_identity = require_identity or report.get("workflow") == "full_definition"
        copy = read_copy(args.copy, expected, record, require_result_identity=require_identity)
        if expected is not None or (record or {}).get("approved_analysis_vars"):
            validate_summary_numbers(copy["summary"], len(copy["display_policy"]["analysis_vars"]))
        errors = questionnaire_copy_errors(copy, record) if record else []
        # Only verify declared markup; semantic completeness remains an author's judgment.
        errors.extend(summary_markup_errors(copy["summary"]))
        if errors:
            print(json.dumps({"ok": False, "errors": errors}, ensure_ascii=False))
            return 1
        result = {"ok": True, "variables": copy["display_policy"]["analysis_vars"]}
        if args.source_json:
            actual = json.loads(Path(args.source_json).read_text(encoding="utf-8-sig"))
            result = compare_content(copy, actual, source=True)
            if actual.get("result_display_names") is not None:
                result["result_order_check"] = check_tree_result_order(
                    copy.get("canonical_summary", copy["summary"]),
                    copy["display_policy"]["analysis_vars"], actual["result_display_names"])
        if args.note:
            result = validate_note(args.copy, args.note, args.analysis_codebook, record, expected)
        if args.export:
            Path(args.export).write_text(json.dumps(copy, ensure_ascii=False, indent=2), encoding="utf-8")
        if record is not None:
            result["result_order_check"] = copy.get("result_order_check", {"scope": "not_checked"})
            result["result_facts_not_checked"] = copy.get("result_facts_not_checked", {})
            result["result_labels"] = copy.get("result_labels", {})
            result["result_labels_not_checked"] = copy.get("result_labels_not_checked", copy["display_policy"]["analysis_vars"])
            result["questionnaire_check"] = {
                "scope": "record_to_copy" if record.get("schema_version", 0) >= 6 else "not_checked_legacy_record",
                "original_material_check": "not_performed_by_this_command",
            }
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
