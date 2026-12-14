"""Separate source quotations from reader-facing questionnaire text.

Checks compare registered display strings; they do not certify translation quality.
Legacy records without a display policy retain their original comparison behavior.
"""
import re
from questionnaire_groups import (period_key, period_keys, original_options, question_matches, validate_display_titles, unverified_question_periods,
    shared_question_info as _shared_question_info, referenced_options as _referenced_options,
    referenced_jump_options as _referenced_jump_options)


POLICY = "chinese_v1"


def requires_questionnaire_display(item):
    """Research evidence stays registered even when it adds no reader-facing value."""
    required = item.get("display_required", True)
    if not isinstance(required, bool):
        raise ValueError("display_required must be true or false")
    if not required:
        reason = item.get("display_omission_reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("display_omission_reason is required when display_required is false")
        if item.get("rendered_in_copy") is not False:
            raise ValueError("omitted questionnaire evidence must have rendered_in_copy=false")
    return required


def is_plain_paraphrase(item):
    mode = item.get("question_text_mode", "verified_quote")
    if mode not in ("verified_quote", "plain_paraphrase"):
        raise ValueError("question_text_mode must be verified_quote or plain_paraphrase")
    return mode == "plain_paraphrase"


def validate_paraphrase(item):
    """The exception changes available wording, not the required factual evidence."""
    if item.get("question_text_complete") is not False:
        raise ValueError("plain_paraphrase requires question_text_complete=false")
    for field in ("question_text", "paraphrase_reason", "applicable_population", "recall_period"):
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("plain_paraphrase requires " + field)
    for field in ("question_text", "paraphrase_reason"):
        if not re.search(r"[\u3400-\u9fff]", item[field]):
            raise ValueError(field + " must contain Chinese text")
    if not isinstance(item.get("question_id", ""), str):
        raise ValueError("question_id must be text; leave unknown identifiers empty")


def validate_paraphrase_display(item, blocks, normalize, evidence=None):
    """Blocks carry label/module/design, shared by copy and rendered-note checks."""
    validate_paraphrase(item)
    periods = item.get("periods")
    if not isinstance(periods, list) or not periods:
        raise ValueError("plain_paraphrase requires periods")
    supported = set()
    survey_periods = [p for other in evidence or [item] for p in other.get("periods", [])]
    for other in evidence or [item]:
        if (other.get("question_text_mode") == "plain_paraphrase"
                and other.get("source_group") == item.get("source_group")
                and other.get("questionnaire_module") == item.get("questionnaire_module")
                and normalize(other.get("question_text", "")) == normalize(item["question_text"])
                and normalize(other.get("paraphrase_reason", "")) == normalize(item["paraphrase_reason"])):
            for period in other.get("periods", []):
                supported.update(period_keys(str(period), survey_periods))
    for period in periods:
        keys = set(period_keys(str(period), survey_periods))
        matches = [block for block in blocks
                   if keys.intersection(period_keys(block["label"], survey_periods))
                   and (not item.get("questionnaire_module") or block.get("module") == item["questionnaire_module"])
                   and normalize(item["question_text"]) in normalize(block["design"])
                   and normalize(item["paraphrase_reason"]) in normalize(block["design"])]
        if len(matches) != 1:
            raise ValueError(f"{period}: expected one design with verified paraphrase and reason")
        if not set(period_keys(matches[0]["label"], survey_periods)).issubset(supported):
            raise ValueError(f"{period}: paraphrase includes unverified periods")
        if matches[0].get("design_count", 1) != 1 or matches[0].get("design_title") not in ("问卷设计", "问卷设计变化"):
            raise ValueError(f"{period}: expected exactly one questionnaire design note")
        design = matches[0]["design"]
        if not re.search(r"题意概括\s*[:：]", design) or not re.search(r"未取得完整原题的原因\s*[:：]", design):
            raise ValueError(f"{period}: paraphrase and reason must be explicitly labelled")


def display_question(item, record):
    policy = record.get("questionnaire_display_policy")
    if policy not in (None, POLICY):
        raise ValueError(f"unknown questionnaire_display_policy: {policy}")
    display = item.get("display")
    if display is None and policy is None:
        return str(item.get("question_text", "")), []
    if not isinstance(display, dict):
        raise ValueError(f"{item.get('question_id', '?')}: display is required")
    text = display.get("question_text")
    instructions = display.get("instructions", [])
    if not isinstance(text, str) or not re.search(r"[\u3400-\u9fff]", text):
        raise ValueError("display.question_text must contain the Chinese question")
    if not isinstance(instructions, list) or any(
        not isinstance(line, str) or not re.search(r"[\u3400-\u9fff]", line)
        for line in instructions
    ):
        raise ValueError("display.instructions must be a list of Chinese instructions")
    return text, instructions


def _chinese(text, field):
    if not isinstance(text, str) or not re.search(r"[\u3400-\u9fff]", text):
        raise ValueError(f"{field} must contain Chinese text")


def _condition_ids(text):
    # DN005_OtherCountry and DN005 denote the same question, DN0050 does not.
    return {identifier for identifier in re.findall(r"(?<![A-Za-z0-9_])([A-Z]+\d+(?:-\d+)*)(?=_|[^A-Za-z0-9_]|$)", str(text))
            if not re.fullmatch(r"W\d+", identifier)}


def _destination_ids(text, registered=()):
    # MN identifiers denote program flags, not destination questions.
    identifiers = {identifier for identifier in _condition_ids(text) if not re.fullmatch(r"MN\d+", identifier)}
    # Sequence checks also know the real question identifiers for this period/group.
    # Match whole identifiers, including names without digits, without treating prose as IDs.
    identifiers.update(identifier for identifier in registered
                       if re.search(r"(?<![A-Za-z0-9_])" + re.escape(identifier)
                                    + r"(?![A-Za-z0-9_])", str(text)))
    return identifiers


def _question_alias(identifier):
    match = re.fullmatch(r"([A-Z]+\d+)(?:_[A-Za-z0-9_]*)?", str(identifier))
    return match[1] if match else str(identifier)


def display_route_destination(destination, item, record, period):
    """Resolve only verified targets in this period/group to their display titles."""
    evidence = record.get("questionnaire_evidence", [])
    validate_display_titles(evidence)
    candidates = {}
    for target in evidence:
        if (not {period_key(period)}.intersection(
                period_key(value) for value in target.get("periods", []))
                or target.get("questionnaire_module", "") != item.get("questionnaire_module", "")):
            continue
        identifier = str(target.get("question_id", ""))
        if identifier:
            for alias in {identifier, _question_alias(identifier)}:
                candidates.setdefault(alias, []).append(target)
    replacements = {}
    for identifier, targets in candidates.items():
        titles = {target.get("display", {}).get("question_title", target["question_id"])
                  for target in targets}
        if len(titles) == 1 and all(target.get("display", {}).get("question_title_source") for target in targets):
            replacements[identifier] = next(iter(titles))
    if not replacements:
        return destination
    pattern = r"(?<![A-Za-z0-9_])(?:" + "|".join(
        re.escape(identifier) for identifier in sorted(replacements, key=len, reverse=True)) + r")(?![A-Za-z0-9_])"
    return re.sub(pattern, lambda match: replacements[match[0]], destination)


def _question_alias_map(identifiers):
    identifiers = [str(identifier) for identifier in identifiers]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate questionnaire question ids")
    short_ids = [_question_alias(identifier) for identifier in identifiers]
    # Suffixes may distinguish real questions in one period (DA050_1/DA050_2).
    # Only a unique short identifier can safely stand for a longer identifier.
    return {identifier: short if short_ids.count(short) == 1 else identifier
            for identifier, short in zip(identifiers, short_ids)}


def _alias_declarations(text, aliases=None):
    # Change reference identifiers only, never quoted questions or CAPI routes.
    alias_ids = lambda value: re.sub(r"(?<![A-Za-z0-9_])[A-Z]+\d+_[A-Za-z0-9_]+(?![A-Za-z0-9_])",
        lambda m: _question_alias(m[0]) if aliases is None else aliases.get(m[0], m[0]), value)
    text = re.sub(r"[^。\n]*(?:选项|跳题规则)[^。\n]*相同。", lambda m: alias_ids(m[0]), text)
    return re.sub(r"(共同(?:选项|跳题)（)([^）]+)(）)",
                  lambda m: m[1] + alias_ids(m[2]) + m[3], text)


def _alias_entries(entries, aliases):
    return [(aliases[entry[0]], entry[1], _alias_declarations(entry[2], aliases) if len(entry) > 2 else "")
            for entry in entries]


def referenced_options(text, question_id, entries):
    aliases = _question_alias_map(entry[0] for entry in entries)
    return _referenced_options(_alias_declarations(text, aliases), aliases.get(question_id, question_id),
                               _alias_entries(entries, aliases))


def validate_following_option_evidence(label, module, entries, evidence, survey_periods=None, identities=None):
    """The full source and every displayed target still need period evidence."""
    if not any("下列题目选项与" in entry[2] for entry in entries):
        return
    targets = [identifier for identifier, _, instructions in entries
               if referenced_options(instructions, identifier, entries) or "下列题目选项与" in instructions]
    targets = [(identities or {}).get(identifier, identifier) for identifier in targets]
    errors = unverified_question_periods(label, targets, evidence, module, survey_periods, check_all_labels=True)
    if errors:
        raise ValueError(errors[0])
    declared = set(period_keys(label, survey_periods))
    for item in evidence:
        if item.get("response_type") == "closed_options" or (item.get("questionnaire_module") and item["questionnaire_module"] != module):
            continue
        if any(period_key(period) in declared and any(
                question_matches(identifier, item.get("question_id", ""), period, item) for identifier in targets)
               for period in item.get("periods", [])):
            raise ValueError("下列题目选项说明只能覆盖封闭选项题：" + item.get("question_id", ""))


def referenced_jump_options(question_id, entries):
    aliases = _question_alias_map(entry[0] for entry in entries)
    return _referenced_jump_options(aliases.get(question_id, question_id), _alias_entries(entries, aliases))


def shared_question_info(design, question_id=None, question_ids=None):
    aliases = None if question_ids is None else _question_alias_map(question_ids)
    current = (None if question_id is None else _question_alias(question_id)) if aliases is None else aliases.get(question_id, question_id)
    return _shared_question_info(_alias_declarations(design, aliases), current,
                                 None if aliases is None else list(aliases.values()))


def _trigger_codes(text):
    return re.findall(r"(?<![A-Za-z0-9_])(?:a)?(-?\d+)(?![A-Za-z0-9_])", str(text))


def _validate_topic_exit(item, jump, record):
    """Validate a declared exit; source review still verifies the cited evidence.

    Absence of the target from a topic is not proof that the route exits it.
    Keep the real destination and require a non-return finding for every period.
    """
    index = jump.get('source_index')
    if type(index) is not int or not 0 <= index < len(item.get('skip_logic', [])):
        raise ValueError('topic_exit requires a registered source branch')
    source = item['skip_logic'][index]
    findings = jump.get('topic_exit_evidence')
    periods = item.get('periods', [])
    module = item.get('questionnaire_module')
    if not module or not periods or not isinstance(findings, list) or len(findings) != len(periods):
        raise ValueError('topic_exit requires a topic and evidence for every period')
    expected = {period_key(str(p)) for p in periods}
    seen = set()
    for finding in findings:
        if not isinstance(finding, dict):
            raise ValueError('topic_exit evidence must be a period finding')
        period = period_key(str(finding.get('period', '')))
        target = finding.get('destination')
        if period not in expected or period in seen:
            raise ValueError('topic_exit evidence periods must be complete and unique')
        seen.add(period)
        if (finding.get('returns_to_topic') is not False
                or not isinstance(finding.get('evidence'), str) or not finding['evidence'].strip()):
            raise ValueError('topic_exit requires verified non-return evidence')
        if not isinstance(target, str) or not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*', target):
            raise ValueError('topic_exit requires the original destination identifier')
        if ({_question_alias(x) for x in _destination_ids(source['destination'], [target])} != {_question_alias(target)}
                or {_question_alias(x) for x in _destination_ids(jump['destination'], [target])} != {_question_alias(target)}):
            raise ValueError('topic_exit cannot change or hide the original destination')
        internal = {_question_alias(q.get('question_id', ''))
                    for q in record.get('questionnaire_evidence', [])
                    if q.get('questionnaire_module') == module
                    and period in {period_key(str(p)) for p in q.get('periods', [])}}
        # When the paper reuses a number in different sections, keep the real
        # number and record the verified destination section independently.
        target_section = finding.get('destination_questionnaire_section')
        source_section = finding.get('source_questionnaire_section')
        if target_section is not None or source_section is not None:
            if any(not isinstance(x, str) or not x.strip() for x in (source_section, target_section)):
                raise ValueError('topic_exit needs both original source and destination sections')
        different_section = (target_section is not None and
                             target_section.strip().casefold() != source_section.strip().casefold())
        if _question_alias(target) in internal and not different_section:
            raise ValueError('topic_exit destination is inside the same period/topic')


def display_answers(item, record, *, _combine=True):
    """Optional translated answers: preserve source codes and branch identity.

    Older chinese_v1 records keep their original answers when a new field is
    absent. Once present, a field must be complete; never silently fall back.
    Source quotations and CAPI text are read without mutation.
    """
    if validate_uncoded_options(item) and item.get("skip_logic") and "display" not in item:
        raise ValueError("routed uncoded answers require a verified display mapping")
    policy = record.get("questionnaire_display_policy")
    if policy not in (None, POLICY):
        raise ValueError(f"unknown questionnaire_display_policy: {policy}")
    display = item.get("display") or {}
    source_options = item.get("options", [])
    source_jumps = item.get("skip_logic", [])
    options, jumps = source_options, source_jumps
    if "options" in display:
        options = display["options"]
        if not isinstance(options, list) or len(options) != len(source_options):
            raise ValueError("display.options must preserve all source options")
        for i, (translated, source) in enumerate(zip(options, source_options)):
            if not isinstance(translated, dict) or str(translated.get("value")) != str(source["value"]):
                raise ValueError(f"display.options[{i}] changes source code/order")
            _chinese(translated.get("label"), f"display.options[{i}].label")
    if "skip_logic" in display:
        jumps = display["skip_logic"]
        if not isinstance(jumps, list) or len(jumps) != len(source_jumps):
            raise ValueError("display.skip_logic must preserve all source branches")
        indices = [j.get("source_index") if isinstance(j, dict) else None for j in jumps]
        if any(type(i) is not int for i in indices) or sorted(indices) != list(range(len(source_jumps))):
            raise ValueError("display.skip_logic source_index must cover each source branch once")
        for jump in jumps:
            i = jump["source_index"]
            source = source_jumps[i]
            _chinese(jump.get("when"), f"display.skip_logic[{i}].when")
            _chinese(jump.get("destination"), f"display.skip_logic[{i}].destination")
            if _destination_ids(source["destination"]) != _destination_ids(jump["destination"]):
                raise ValueError(f"display.skip_logic[{i}] changes destination question id")
            if _trigger_codes(source["when"]) != _trigger_codes(jump["when"]):
                raise ValueError(f"display.skip_logic[{i}] changes trigger codes")
            own_id = _question_alias(item.get("question_id", ""))
            if _condition_ids(source["when"]) - {own_id} != _condition_ids(jump["when"]) - {own_id}:
                raise ValueError(f"display.skip_logic[{i}] changes trigger question/flag id")
    displayed_jumps = []
    for jump in jumps:
        presentation = jump.get("presentation")
        if presentation is None:
            displayed_jumps.append(jump)
            continue
        if presentation == 'topic_exit':
            _validate_topic_exit(item, jump, record)
            displayed_jumps.append(jump)
            continue
        if presentation == "entry_condition":
            source = source_jumps[jump['source_index']]
            own_id = _question_alias(item.get('question_id', ''))
            if (source.get('kind') != 'entry_condition'
                    or not str(source.get('evidence', '')).strip()
                    or _destination_ids(source['destination'], [own_id]) != {own_id}
                    or not str(jump.get('presentation_reason', '')).strip()):
                raise ValueError('entry_condition requires evidenced source classification and this question as destination')
            continue
        if presentation == "record_note":
            # A codebook's blank-category explanation describes this field's
            # stored value, not a destination question. Keep its full evidence;
            # actual questionnaire routes are registered/displayed separately.
            source = source_jumps[jump['source_index']]
            own_id = _question_alias(item.get('question_id', ''))
            blank_labels = [str(o.get('label', '')) for o in source_options
                            if str(o.get('value', '')).lower() == 'blank']
            unconditional = not re.sub(r'Inapplicable|Partial Interview|INAP|[\s();,:.]', '', source['when'], flags=re.I)
            if ((not unconditional and source['when'] not in blank_labels)
                    or _destination_ids(source['destination']) - {own_id}
                    or not re.search(r'发布.*空白|\bblank\b', source['destination'], re.I)
                    or not str(jump.get('presentation_reason', '')).strip()):
                raise ValueError('record_note requires source blank-category evidence, not a question route')
            continue
        if presentation != "sequence":
            raise ValueError("unknown display.skip_logic presentation")
        # Keep every original branch and its translation; omit only a verified
        # next-question destination within the same recorded questionnaire group.
        declared_next = display.get("next_question")
        for period in item.get("periods", []):
            available = {_question_alias(question.get("question_id", ""))
                         for question in record.get("questionnaire_evidence", [])
                         if period in question.get("periods", []) and question.get("questionnaire_module") == item.get("questionnaire_module")}
            if (not declared_next or declared_next not in available
                    or _destination_ids(jump["destination"], available) != {declared_next}
                    or any(word in jump["destination"] for word in ("结束", "退出"))):
                raise ValueError("sequence must point to the next verified question in the same period/group")
        if not item.get("periods"):
            raise ValueError("sequence requires verified periods")
    record_codes = display.get('record_only_option_values', [])
    if record_codes:
        explanation = display.get('record_only_options_note', '')
        if not isinstance(explanation, str) or not explanation.strip():
            raise ValueError('record-only options need an internal evidence explanation')
        eligible = {str(option['value']) for option in source_options
                    if (str(option['value']).lower() == 'blank'
                        or re.fullmatch(r'Web non-response', option['label'], re.I))}
        if not isinstance(record_codes, list) or not set(record_codes) <= eligible:
            raise ValueError('only explicit blank or Web non-response metadata can leave question options')
        if any(code in _trigger_codes(jump['when']) for code in record_codes for jump in source_jumps):
            raise ValueError('a routing response cannot be removed from question options')
        options = [option for option in options if str(option['value']) not in record_codes]
    if _combine and "combined_options" in display:
        options = _combined_options(item, record)
    return options, displayed_jumps


def validate_display_sequence(item, next_identifier, period=None, evidence=()):
    display = item.get("display") or {}
    if any(j.get("presentation") == "sequence" for j in display.get("skip_logic", [])):
        matches = False
        if next_identifier:
            if period is None:
                matches = _question_alias(next_identifier) == display.get("next_question")
            else:
                matches = question_matches(next_identifier, display.get("next_question"), period)
                targets = [q for q in evidence
                           if q.get("question_id") == display.get("next_question")
                           and q.get("questionnaire_module", "") == item.get("questionnaire_module", "")]
                matches = matches or any(question_matches(next_identifier, display.get("next_question"), period, q)
                                         for q in targets)
        if not matches:
            raise ValueError("sequence destination must be the next displayed verified question")


def rendered_when_matches(when, text):
    """Conjunction fragments must coexist locally; do not infer semantics."""
    normalize = lambda value: re.sub(r"[\s`“”‘’]+", "", str(value))
    fragments = [normalize(part) for part in str(when).split("，且")]
    return all(fragments) and all(part in normalize(text) for part in fragments)


def jump_descriptions(when, options, instructions):
    """A whole option row or one same-question instruction is the unit."""
    result = [option["jump"] for option in options
              if rendered_when_matches(when, option["text"] + " " + option["jump"])]
    result.extend(line for line in instructions
                  if not line.strip().startswith("共同跳题（") and rendered_when_matches(when, line))
    return result


def cross_period_options(text, current_label, question_id, periods):
    """Resolve explicit same-question references to earlier period blocks only.

    periods contains (label, [(id, rendered option strings)], design). Only
    options are returned: this operation NEVER inherits option-attached jumps.
    """
    pattern = (r"([A-Za-z][A-Za-z0-9_]*)\s*的[^。\n]*?选项与\s*"
               r"(Wave\s*\d+[^。\n]*?)\s*的\s*([A-Za-z][A-Za-z0-9_]*)\s*相同。")
    matches = list(re.finditer(pattern, text))
    if not matches:
        # A recognizable unsupported Wave reference must not fall through.
        if re.search(r"选项与\s*Wave\b", text):
            raise ValueError("invalid cross-period option reference")
        return []
    if len(matches) != 1:
        raise ValueError("ambiguous cross-period option references")
    referring, scope, target = matches[0].groups()
    alias = _question_alias(question_id)
    if _question_alias(referring) != alias or _question_alias(target) != alias:
        raise ValueError("cross-period reference must name the same question")
    requested = period_keys(scope)
    current_indices = [i for i, (label, _, _) in enumerate(periods) if label == current_label]
    if len(current_indices) != 1:
        raise ValueError("ambiguous current questionnaire period")
    previous = periods[:current_indices[0]]
    candidates = []
    for key in requested:
        covered = [(label, entries, design) for label, entries, design in previous
                   if key in period_keys(label) and any(_question_alias(identifier) == alias for identifier, _ in entries)]
        if len(covered) != 1:
            raise ValueError("cross-period reference requires one earlier period: " + key)
        label, entries, design = covered[0]
        targets = [(identifier, options) for identifier, options in entries if _question_alias(identifier) == alias]
        if len(targets) != 1:
            raise ValueError("cross-period reference requires one earlier question: " + target)
        target_id, target_options = targets[0]
        common, _ = shared_question_info(design, target_id, [identifier for identifier, _ in entries])
        options = common or original_options(target_options, design, key)
        if not options:
            raise ValueError("cross-period target must display complete options")
        candidates.append(options)
    normalize = lambda values: [re.sub(r"\s+", "", v) for v in values]
    if not candidates or any(normalize(c) != normalize(candidates[0]) for c in candidates[1:]):
        raise ValueError("cross-period option contents differ")
    return candidates[0]

def _combined_options(item, record):
    declaration = item.get("display", {}).get("combined_options")
    if not isinstance(declaration, dict) or not str(declaration.get("evidence", "")).strip():
        raise ValueError("combined options require verified same-question evidence")
    ids = declaration.get("evidence_ids")
    order = declaration.get("values")
    if (not isinstance(ids, list) or len(ids) < 2 or len(set(ids)) != len(ids)
            or item.get("evidence_id") not in ids):
        raise ValueError("combined options require unique member evidence identities")
    all_items = record.get("questionnaire_evidence", [])
    members = []
    for identity in ids:
        found = [entry for entry in all_items if entry.get("evidence_id") == identity]
        if len(found) != 1:
            raise ValueError("combined option member is missing or ambiguous")
        members.append(found[0])
    norm = lambda value: re.sub(r"\s+", " ", str(value)).strip()
    options = {}
    labels = {}
    member_orders = []
    for member in members:
        if member.get("display", {}).get("combined_options") != declaration:
            raise ValueError("combined option membership must be explicit on every field")
        if member.get("response_type") != "closed_options" or not requires_questionnaire_display(member):
            raise ValueError("combined options require displayed categorical source fields")
        if (not item.get("periods") or set(member.get("periods", [])) != set(item["periods"])
                or any(not norm(item.get(key, "")) or norm(member.get(key, "")) != norm(item[key])
                       for key in ("question_text", "questionnaire_module", "applicable_population", "recall_period"))
                or norm(member.get("display", {}).get("question_title")) != norm(item.get("display", {}).get("question_title"))):
            raise ValueError("combined options cannot cross questions, periods, populations or modules")
        translated, unused_jumps = display_answers(member, record, _combine=False)
        member_orders.append([str(option['value']) for option in translated])
        original = {str(option["value"]): norm(option["label"]) for option in member.get("options", [])}
        for option in translated:
            value = str(option["value"])
            if value in options and (labels[value] != original[value] or norm(options[value]["label"]) != norm(option["label"])):
                raise ValueError("combined option code has conflicting labels")
            options[value] = option
            labels[value] = original[value]
    if (not isinstance(order, list) or len(set(order)) != len(order)
            or set(order) != set(options)):
        raise ValueError("combined options must preserve the complete source-code union")
    positions = {value: i for i, value in enumerate(order)}
    if any([positions[value] for value in values] != sorted(positions[value] for value in values) for values in member_orders):
        raise ValueError("combined options cannot reverse source option order")
    return [options[value] for value in order]



def _uncoded_route_ok(item, declaration, options, display):
    """Only proved, labelled single-choice jumps. Keep source codes null."""
    jumps = item.get("skip_logic")
    if item.get("skip_logic_status") == "none":
        return jumps == []
    if (item.get("skip_logic_status") != "recorded" or not isinstance(jumps, list)
            or not jumps or declaration["selection"] != "single"
            or not isinstance(options, list) or not all(isinstance(o, dict) for o in options)
            or item.get("unverified_nonessential_routes")):
        return False
    labels = {o.get("value"): o.get("label") for o in options
              if isinstance(o.get("value"), str) and o["value"].strip()
              and isinstance(o.get("label"), str) and o["label"].strip()}
    if len(labels) != len(options) or len(set(labels.values())) != len(options):
        return False
    used = set()
    for route in jumps:
        if (not isinstance(route, dict)
                or not all(isinstance(route.get(f), str) and route[f].strip()
                           for f in ("when", "destination", "evidence"))
                or not re.search(r"[A-Za-z]+[0-9]+", route["destination"])):
            return False
        key = route.get("option_value")
        if route.get("kind") == "upstream_skip":
            if key is not None or not _condition_ids(route["when"]) - {_question_alias(item["question_id"])}:
                return False
        elif (route.get("kind") != "option_skip" or not isinstance(key, str)
              or key in used or key not in labels or labels[key] != route["when"]):
            return False
        else:
            used.add(key)
    if not used:
        return False
    if "display" not in item:
        return True
    rows = display.get("options")
    translated = display.get("skip_logic")
    if (not isinstance(rows, list) or len(rows) != len(options)
            or any(not isinstance(row, dict) or row.get("value") != option["value"]
                   or not isinstance(row.get("label"), str) or not row["label"].strip()
                   for row, option in zip(rows, options))
            or len({row["label"] for row in rows}) != len(rows)
            or not isinstance(translated, list) or len(translated) != len(jumps)):
        return False
    targets = {row["value"]: row["label"] for row in rows}
    indices = set()
    for shown in translated:
        if not isinstance(shown, dict):
            return False
        ix = shown.get("source_index")
        if type(ix) is not int or ix not in range(len(jumps)) or ix in indices:
            return False
        indices.add(ix)
        src = jumps[ix]
        expected = targets[src["option_value"]] if src["kind"] == "option_skip" else src["when"]
        if (shown.get("when") != expected or shown.get("destination") != src["destination"]
                or shown.get("presentation") not in (None, "topic_exit")):
            return False
    return True


def validate_uncoded_options(item):
    """Narrow declaration only; original-material facts require human review."""
    if "uncoded_options" not in item:
        return False
    d = item["uncoded_options"]
    opts = item.get("options")
    display = item.get("display") or {}
    if (not isinstance(d, dict) or set(d) != {"selection", "value_role", "evidence"}
            or d.get("selection") not in ("single", "multiple")
            or d.get("value_role") != "local_identity_not_original_code"
            or not isinstance(d.get("evidence"), str) or not d["evidence"].strip()
            or not isinstance(item.get("periods"), list) or len(item["periods"]) != 1
            or item.get("response_type") != "closed_options"
            or item.get("local_material_status") != "verified"
            or item.get("question_text_mode") != "verified_quote"
            or item.get("question_text_complete") is not True
            or item.get("options_complete") is not True
            or not _uncoded_route_ok(item, d, opts, display)
            or "combined_options" in display or display.get("record_only_option_values")
            or not isinstance(opts, list) or not opts
            or any(not isinstance(o, dict) or "original_code" not in o or o["original_code"] is not None for o in opts)):
        raise ValueError("uncoded_options requires one period, evidenced single or multiple selection, null original codes, and no jumps except verified single-select option routing; no record-only or combined options")
    return True


def original_option_comparison(item, expected_options):
    if not validate_uncoded_options(item):
        return [f"{o['value']} {o['label']}" for o in expected_options]
    if len(expected_options) != len(item["options"]):
        raise ValueError("uncoded_options must preserve all labels")
    return [o["label"] for o in expected_options]


def validate_uncoded_reference(item, record, period, question_id, entries):
    """Allow only same-block earlier, fully evidenced unnumbered option sets.

    Callers supply entries from one rendered module/period. Reuse the scoped
    reference parser for ordering, uniqueness and placement, never for jumps.
    Label/order comparisons against visible rows remain in both callers.
    """
    if item.get("skip_logic"):
        raise ValueError("uncoded routed items must show their own options")
    validate_uncoded_options(item)
    markers = [(identifier, [identifier] if options else [], instructions)
               for identifier, options, instructions in entries]
    target = referenced_options("", question_id, markers)
    if not target:
        # Historical per-question references remain scoped to these entries.
        own_text = next((text for identifier, _, text in entries if identifier == question_id), "")
        target = referenced_options(own_text, question_id, markers)
    if len(target) != 1:
        raise ValueError("uncoded shared options require one earlier full question")
    candidates = [q for q in record.get("questionnaire_evidence", [])
                  if str(period) in [str(p) for p in q.get("periods", [])]
                  and q.get("questionnaire_module") == item.get("questionnaire_module")
                  and question_matches(target[0], q.get("question_id", ""), period, q)
                  and requires_questionnaire_display(q)]
    if len(candidates) != 1 or not validate_uncoded_options(candidates[0]):
        raise ValueError("uncoded reference source must have same-period unnumbered evidence")
    source = candidates[0]
    current_options, _ = display_answers(item, record)
    source_options, _ = display_answers(source, record)
    normalize = lambda values: [re.sub(r"[\s`]+", "", v) for v in values]
    if (item["uncoded_options"]["selection"] != source["uncoded_options"]["selection"]
            or normalize(original_option_comparison(item, current_options)) !=
               normalize(original_option_comparison(source, source_options))):
        raise ValueError("uncoded shared option labels/order/selection differ")
