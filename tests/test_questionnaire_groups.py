"""Grouped copy and rendered-note checks must retain per-period evidence checks."""
from pathlib import Path
from html import escape
import copy
import json
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_reader_copy import read_questionnaire_copy, questionnaire_copy_errors
from check_definition_readability import validate_questionnaire_rendering
from questionnaire_groups import period_keys

design = ('共同问卷。原问卷选项编码（Wave 1）：1=Yes；2=No。'
          '原问卷选项编码（Wave 2）：01=Yes；02=No。')
questionnaire = '### Wave 1–2\n\n' + design + '\n\n#### Q1\n\n感到孤独吗？\n\n- Yes\n- No\n'
record = {'schema_version': 6, 'questionnaire_evidence': [
    {'question_id': 'Q1', 'question_text': '感到孤独吗？', 'periods': ['Wave ' + str(w)],
     'response_type': 'closed_options', 'options': [{'value': codes[0], 'label': 'Yes'}, {'value': codes[1], 'label': 'No'}],
     'skip_logic': [], 'rendered_in_copy': True, 'copy_locator': '文案.md > Wave 1–2 > Q1'}
    for w, codes in [(1, ['1', '2']), (2, ['01', '02'])]]}


def rendered(text):
    blocks = []
    for key, group in read_questionnaire_copy(text).items():
        body = ''.join('<div data-summary-questionnaire-line="true"><b data-summary-question-id="true">'
                       + escape(q['id']) + '</b>' + escape(q['text'])
                       + ''.join('<span data-summary-question-option="true">' + escape(o['text']) + '</span>' for o in q['options'])
                       + '</div>' for q in group['questions'])
        blocks.append('<section data-raw-source-period="' + key + '" data-label="' + escape(group['label']) + '">'
                      '<div data-summary-period-note="true"><b data-summary-period-note-title="true">问卷设计</b>'
                      + escape(group['design']) + '</div>' + body + '</section>')
    return ''.join(blocks)


def check(text, evidence, good):
    errors = questionnaire_copy_errors({'questionnaire': read_questionnaire_copy(text)}, evidence)
    assert bool(errors) != good, errors
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / 'definition_search_record.json').write_text(json.dumps(evidence, ensure_ascii=False), encoding='utf-8')
        (root / 'note.md').write_text(rendered(text), encoding='utf-8')
        try:
            result = validate_questionnaire_rendering(root, root, 'note.md')
        except (ValueError, SystemExit):
            assert not good
        else:
            assert good, result
            assert result['rendered_question_periods'] == 2


check(questionnaire, record, True)
check(questionnaire.replace('Wave 1–2', 'Wave 1'), record, False)
check(questionnaire.replace('01=Yes', '02=Yes'), record, False)
check(questionnaire.replace('- No', '- Maybe'), record, False)
check(questionnaire.replace('感到孤独吗？', '感到快乐吗？'), record, False)
check(questionnaire + questionnaire.replace('### Wave 1–2', '### Wave 2'), record, False)
changed = copy.deepcopy(record)
changed['questionnaire_evidence'][1]['question_text'] = '过去一个月感到孤独吗？'
check(questionnaire, changed, False)
assert period_keys('2011年；2015年') == ['2011', '2015']
assert period_keys('Wave 1–11') == ['wave' + str(i) for i in range(1, 12)]
assert period_keys('Wave 1、Wave 2、Wave 4–9：出生国与国籍的共同问题') == ['wave1','wave2'] + ['wave'+str(i) for i in range(4,10)]
assert period_keys('Wave 4–5：模块说明含 Wave 9') == ['wave4','wave5']
assert period_keys('Wave 2：全日制教育年数') == ['wave2']
assert period_keys('Wave 1、Wave 4–5: 不连续时期') == ['wave1','wave4','wave5']
print('GROUPED_QUESTIONNAIRE_PASS: copy/rendered scope, text, codes, labels, overlap and real differences')

# Printed numeric identifiers use the same explicitly scoped answer references.
numeric_copy = ('### 2011 年\n\n#### 问卷设计\n\n两题分别作答。\n\n'
                '#### 12\n\n第一项回答？\n\n- 0 否\n- 1 是\n\n14 的选项与 12 相同。\n\n'
                '#### 14\n\n第二项回答？\n')
numeric_record = {'schema_version': 6, 'questionnaire_evidence': [
    dict(question_id=qid, question_text=stem, periods=['2011'], response_type='closed_options',
         options=[dict(value='0', label='否'), dict(value='1', label='是')], skip_logic=[])
    for qid, stem in [('12', '第一项回答？'), ('14', '第二项回答？')]]}
assert not questionnaire_copy_errors({'questionnaire': read_questionnaire_copy(numeric_copy)}, numeric_record)
assert questionnaire_copy_errors({'questionnaire': read_questionnaire_copy(numeric_copy.replace('14 的选项与 12 相同。', ''))}, numeric_record)
try:
    read_questionnaire_copy(numeric_copy.replace('14 的选项与 12 相同。', '15 的选项与 12 相同。'))
except ValueError:
    pass
else:
    raise AssertionError('numeric option references cannot name an undisplayed question')
print('NUMERIC_QUESTION_REFERENCE_PASS: source coverage, missing reference, foreign target')

from questionnaire_groups import unverified_question_periods
years = list(range(2004, 2023, 2))
ev = [{'question_id':'D110', 'periods':[str(y)]} for y in years]
assert not unverified_question_periods('2004–2022 年', ['D110'], ev, survey_periods=years)
assert unverified_question_periods('2004–2022 年', ['D110'], ev[:-1], survey_periods=years)
assert unverified_question_periods('2004–2022 年', ['D110'], ev[:2]+ev[3:], survey_periods=years)
assert unverified_question_periods('2004–2022 年', ['D110'], ev, survey_periods=years[:2]+years[3:])
assert unverified_question_periods('2004–2024 年', ['D110'], ev, survey_periods=years)
assert unverified_question_periods('2004–2022 年', ['D110'], ev)
assert not unverified_question_periods('2004–2010、2014 年', ['D110'], ev, survey_periods=years)
print('REGULAR_YEAR_LABEL_PASS: fixed interval, missing evidence, irregular scope and boundaries')

# A static register's publication span is not an interview cycle. It must not
# change the scope checks for questions asked in the actual biennial interviews.
static_span_record = {'schema_version': 6,
    'questionnaire_coverage': [{'period': str(y), 'status': 'questionnaire'} for y in years]
        + [{'period': '1992–2022', 'status': 'not_applicable'}],
    'questionnaire_evidence': [dict(question_id='D110', question_text='是否吸烟？',
        periods=[str(y)], response_type='closed_options',
        options=[dict(value='1', label='是'), dict(value='2', label='否')], skip_logic=[],
        rendered_in_copy=True, copy_locator='2004–2022年/D110') for y in years]}
static_span_copy = '### 2004–2022 年\n\n#### 问卷设计\n\n每两年访谈。\n\n#### D110\n\n是否吸烟？\n\n- 1 是\n- 2 否\n'
assert not questionnaire_copy_errors({'questionnaire': read_questionnaire_copy(static_span_copy)}, static_span_record)
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    (root / 'definition_search_record.json').write_text(json.dumps(static_span_record, ensure_ascii=False), encoding='utf-8')
    (root / 'note.md').write_text(rendered(static_span_copy), encoding='utf-8')
    assert validate_questionnaire_rendering(root, root, 'note.md')['rendered_question_periods'] == len(years)
missing_interview = copy.deepcopy(static_span_record)
missing_interview['questionnaire_evidence'].pop(3)
assert questionnaire_copy_errors({'questionnaire': read_questionnaire_copy(static_span_copy)}, missing_interview)
print('STATIC_REGISTER_SCOPE_PASS: static span excluded; missing interview evidence still rejected')

from questionnaire_display import display_answers

def combined_options_fixture():
    declaration = dict(evidence_ids=['first','second'], values=['10','11','99'], evidence='Same original multiple-response question, verified order.')
    entries=[]
    for ident, options in [('first',[{'value':'10','label':'Tablet'},{'value':'99','label':'Unknown'}]),
                           ('second',[{'value':'11','label':'Patch'}])]:
        entries.append(dict(evidence_id=ident,question_id=ident,question_text='Which forms have you used?',
            periods=['2011'],questionnaire_module='Treatment',applicable_population='Adults',recall_period='Ever',
            response_type='closed_options',options=options,skip_logic=[],
            display=dict(question_title='first',options=[dict(value=o['value'],label={'10':'片剂','11':'贴片','99':'不知道'}[o['value']]) for o in options],skip_logic=[],combined_options=copy.deepcopy(declaration))))
    return dict(questionnaire_display_policy='chinese_v1',questionnaire_evidence=entries)

combined=combined_options_fixture()
for member in combined['questionnaire_evidence']:
    answers,jumps=display_answers(member,combined)
    assert [a['value'] for a in answers]==['10','11','99'] and jumps==[]
for change in ('missing_member','period','question','population','module','undeclared_member','missing_code','changed_code','reversed_order'):
    broken=combined_options_fixture(); a,b=broken['questionnaire_evidence']
    if change=='missing_member': broken['questionnaire_evidence'].pop()
    elif change=='period': b['periods']=['2013']
    elif change=='question': b['question_text']='Different question'
    elif change=='population': b['applicable_population']='Children'
    elif change=='module': b['questionnaire_module']='Another module'
    elif change=='undeclared_member': b['display'].pop('combined_options')
    elif change=='missing_code':
        for m in (a,b):m['display']['combined_options']['values']=['10','11']
    elif change=='reversed_order':
        for m in (a,b):m['display']['combined_options']['values']=['99','10','11']
    else: b['display']['options'][0]['value']='12'
    try:display_answers(a,broken)
    except ValueError:pass
    else:raise AssertionError('Invalid combined options accepted: '+change)
print('COMBINED_QUESTION_OPTIONS_PASS: exact union/order; missing member, period, question, population, module, incomplete union, recoding and reversed source order rejected')

# Published codebooks may supply an explicitly named, ordered code legend.
codebook_questionnaire = ('### Wave 1–2\n\n'
    '发布代码本选项编码（Wave 1）：1=Yes；2=No。'
    '发布代码本选项编码（Wave 2）：01=Yes；02=No。\n\n'
    '#### Q1\n\n感到孤独吗？\n\n- Yes\n- No\n')
codebook_record = {'schema_version': 6, 'questionnaire_evidence': [
    {'question_id': 'Q1', 'question_text': '感到孤独吗？', 'periods': ['Wave ' + str(w)],
     'response_type': 'closed_options',
     'options': [{'value': codes[0], 'label': 'Yes'}, {'value': codes[1], 'label': 'No'}],
     'skip_logic': [], 'rendered_in_copy': True, 'copy_locator': '文案.md > Wave 1–2 > Q1'}
    for w, codes in [(1, ['1', '2']), (2, ['01', '02'])]]}
check(codebook_questionnaire, codebook_record, True)
check(codebook_questionnaire.replace('01=Yes', '09=Yes'), codebook_record, False)
check(codebook_questionnaire.replace('02=No', '02=Wrong label'), codebook_record, False)
print('CODEBOOK_LEGEND_PASS: copy/rendered checks retain exact period, code, label and order')
