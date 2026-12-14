"""Unnumbered questionnaire options and verified single-choice routing."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from questionnaire_display import validate_uncoded_options, original_option_comparison
import check_definition_source_record as source_checker
from check_reader_copy import read_questionnaire_copy, questionnaire_copy_errors, route_matches
from check_definition_readability import validate_questionnaire_rendering
from test_questionnaire_display_answers import markup


def fixture():
    item = {
        'evidence_id': 'q1', 'source_group':'group', 'question_id':'Q001',
        'question_text':'Original question.', 'question_text_mode':'verified_quote',
        'question_text_complete':True, 'periods':['2011'], 'response_type':'closed_options',
        'options':[{'value':'item_a','original_code':None,'label':'Apple'},
                   {'value':'item_b','original_code':None,'label':'None'}],
        'options_complete':True, 'skip_logic_status':'none', 'skip_logic':[],
        'local_material_status':'verified', 'rendered_in_copy':True, 'copy_locator':'问卷',
        'uncoded_options':{'selection':'multiple','value_role':'local_identity_not_original_code',
                           'evidence':'Source page 3 has unnumbered options.'},
        'display':{'question_text':'您拥有下列物品吗？', 'instructions':[],
                   'options':[{'value':'item_a','label':'苹果'}, {'value':'item_b','label':'None 没有'}],
                   'skip_logic':[]}}
    return {'schema_version':6, 'questionnaire_display_policy':'chinese_v1',
            'questionnaire_evidence':[item]}


def copy_text():
    return '### 2011 年\n问卷说明。\n\n#### Q001\n您拥有下列物品吗？\n- 苹果\n- None 没有\n'


def routed_fixture():
    record = fixture()
    q = record['questionnaire_evidence'][0]
    q['uncoded_options']['selection'] = 'single'
    q.update(question_id='Q002', question_text='Do you own a bicycle?',
             skip_logic_status='recorded', skip_logic=[
                 dict(kind='option_skip', option_value='item_b', when='No',
                      destination='跳至 Q004', evidence='Page 3, Q002, No arrow.'),
                 dict(kind='upstream_skip', when='Q001 回答否',
                      destination='跳至 Q004', evidence='Page 2, Q001, No arrow.')])
    for option, label in zip(q['options'], ['Yes', 'No']):
        option['label'] = label
    q['display'].update(question_text='您有自行车吗？',
                        options=[dict(value='item_a', label='是'), dict(value='item_b', label='否')],
                        skip_logic=[dict(source_index=0, when='否', destination='跳至 Q004'),
                                    dict(source_index=1, when='Q001 回答否', destination='跳至 Q004')])
    # The upstream instruction deliberately repeats the trigger and destination.
    text = ('### 2011 年\n问卷说明。\n\n#### Q002\n您有自行车吗？\n'
            '- 是\n- 否 → 跳至 Q004\n跳题说明：Q001 回答否 → 跳至 Q004\n')
    return text, record


class UncodedTests(unittest.TestCase):
    def check_both(self, text, record, good):
        try:
            errors = questionnaire_copy_errors({'questionnaire':read_questionnaire_copy(text)},record)
        except ValueError:
            if good: raise
            errors = ['invalid scoped reference']
        self.assertEqual(not errors, good, errors)
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            (p/'definition_search_record.json').write_text(json.dumps(record,ensure_ascii=False),encoding='utf-8')
            try:
                rendered = markup(text)
            except ValueError:
                if good: raise
                return  # Invalid scoped declarations are rejected before rendering.
            (p/'note.md').write_text(rendered,encoding='utf-8')
            if good:
                validate_questionnaire_rendering(p,p,'note.md')
            else:
                with self.assertRaises((ValueError,SystemExit)):
                    validate_questionnaire_rendering(p,p,'note.md')

    def test_text_and_render_exact_labels_and_order(self):
        r=fixture();s=copy_text();self.check_both(s,r,True)
        for bad in [s.replace('苹果','橙子'), s.replace('- 苹果\n- None 没有','- None 没有\n- 苹果'),
                    s.replace('- None 没有','- 2 None 没有')]:
            with self.subTest(bad=bad): self.check_both(bad,r,False)

    def test_declaration_fails_closed(self):
        mutations=[lambda q:q.update(uncoded_options=None),lambda q:q['uncoded_options'].update(evidence=''),
          lambda q:q['uncoded_options'].update(selection='unspecified'),
          lambda q:q['uncoded_options'].update(value_role='original_code'),
          lambda q:q['options'][0].pop('original_code'),lambda q:q['options'][0].update(original_code='1'),
          lambda q:q.update(periods=['2011','2013']),lambda q:q.update(skip_logic_status='unknown'),
          lambda q:q.update(local_material_status='missing'),lambda q:q.update(options_complete=False),
          lambda q:q.update(question_text_complete=False),lambda q:q.update(response_type='open_value'),
          lambda q:q['display'].update(combined_options={}),
          lambda q:q['display'].update(record_only_option_values=['item_a'])]
        self.assertTrue(validate_uncoded_options(fixture()['questionnaire_evidence'][0]))
        for change in mutations:
            q=fixture()['questionnaire_evidence'][0];change(q)
            with self.subTest(change=change),self.assertRaises(ValueError): validate_uncoded_options(q)

    def test_single_selection_keeps_uncoded_labels_and_order(self):
        r=fixture(); q=r['questionnaire_evidence'][0]
        q['uncoded_options']['selection']='single'
        q['display']['question_text']='过去两周睡眠情况频率如何？'
        q['options']=[{'value':f'option_{i}', 'original_code':None, 'label':label}
                      for i,label in enumerate(['None','Several days','At least a week','Nearly daily'],1)]
        q['display']['options']=[{'value':f'option_{i}', 'label':label}
                                 for i,label in enumerate(['完全没有','有几天','至少一周','几乎每天'],1)]
        text='### 2011 年\n问卷说明。\n\n#### Q001\n过去两周睡眠情况频率如何？\n- 完全没有\n- 有几天\n- 至少一周\n- 几乎每天\n'
        self.check_both(text,r,True)
        self.check_both(text.replace('- 有几天\n- 至少一周','- 至少一周\n- 有几天'),r,False)
        self.check_both(text.replace('- 完全没有','- 0 完全没有'),r,False)
        bad=copy.deepcopy(r);bad['questionnaire_evidence'][0]['options'][0]['original_code']='0'
        with self.assertRaises(ValueError): validate_uncoded_options(bad['questionnaire_evidence'][0])

    def check_source(self, record):
        record = copy.deepcopy(record)
        record['database'] = 'TEST'
        q = record['questionnaire_evidence'][0]
        q.update(local_material_path='source.txt', locator='page 3', evidence_steps=[1],
                 applicable_population='adult', recall_period='not applicable')
        record['questionnaire_coverage'] = [dict(source_group='group', period='2011',
            status='questionnaire', evidence_ids=['q1'], reason='covered')]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'source.txt').write_text('Source.', encoding='utf-8')
            with patch.dict(source_checker.LOCAL_EVIDENCE_ROOTS, TEST=root):
                source_checker.validate_questionnaire_evidence(
                    record, [dict(step=1, action='official_material_review')], {'group': {'2011'}})

    def test_source_gate_validates_even_omitted_questions(self):
        r = fixture()
        q = r['questionnaire_evidence'][0]
        q.update(display_required=False, display_omission_reason='test omitted',
                 rendered_in_copy=False, copy_locator='不展示：test')
        self.check_source(r)
        q['uncoded_options']['selection'] = 'single'
        self.check_source(r)
        q['uncoded_options'] = None
        with self.assertRaises(ValueError): self.check_source(r)

    def test_routed_source_requires_verified_single_choice(self):
        text, record = routed_fixture()
        self.check_source(record)
        before = copy.deepcopy(record)
        before['questionnaire_evidence'][0].pop('display')
        self.check_source(before)
        self.check_both(text, before, False)
        for case, mutate in {
            'multiple': lambda q: q['uncoded_options'].update(selection='multiple'),
            'published code': lambda q: q['options'][1].update(original_code='5'),
            'option evidence': lambda q: q['skip_logic'][0].pop('evidence'),
            'upstream evidence': lambda q: q['skip_logic'][1].update(evidence=' '),
            'upstream id': lambda q: q['skip_logic'][1].update(when='回答否'),
            'option id': lambda q: q['skip_logic'][0].update(option_value='item_a'),
            'original label': lambda q: q['skip_logic'][0].update(when='Yes'),
            'duplicate trigger': lambda q: q['skip_logic'].append(q['skip_logic'][0].copy()),
            'upstream alone': lambda q: q['skip_logic'].pop(0),
        }.items():
            bad = copy.deepcopy(before)
            mutate(bad['questionnaire_evidence'][0])
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.check_source(bad)

    def test_routed_single_choice_requires_the_exact_visible_row(self):
        text, record = routed_fixture()
        self.check_both(text, record, True)
        for old, new in [
            ('- 否', '- 没有'), ('- 否', '- 5 否'),
            ('- 否 → 跳至 Q004', '- 否'),
            ('- 否 → 跳至 Q004', '- 否 → 跳至 Q005'),
            ('- 是\n- 否 → 跳至 Q004', '- 是 → 跳至 Q004\n- 否'),
            ('- 是', '- 是 → 跳至 Q004'),
            ('Q001 回答否', 'Q001 回答是'),
        ]:
            with self.subTest(old=old, new=new):
                self.assertIn(old, text)
                self.check_both(text.replace(old, new, 1), record, False)
        record['questionnaire_evidence'][0]['display']['skip_logic'][0]['when'] = '是'
        with self.assertRaises(ValueError): self.check_source(record)
        self.check_both(text, record, False)

    def test_routed_single_choice_checks_the_whole_destination(self):
        text, record = routed_fixture()
        for prefix in ('- 否 → ', '跳题说明：Q001 回答否 → '):
            for wrong in ('跳至 Q004-1', '跳至 Q004 或跳至 Q005', '跳至 Q005 → 跳至 Q004'):
                with self.subTest(prefix=prefix, wrong=wrong):
                    self.check_both(text.replace(prefix + '跳至 Q004', prefix + wrong), record, False)

        # A registered subquestion is a valid destination in its own right.
        item = record['questionnaire_evidence'][0]
        for routes in (item['skip_logic'], item['display']['skip_logic']):
            routes[0]['destination'] = '跳至 Q004-1'
        self.check_source(record)
        self.check_both(text.replace('跳至 Q004', '跳至 Q004-1', 1), record, True)
        self.check_both(text, record, False)

    def test_uncoded_topic_exit_cannot_mask_another_destination(self):
        def matches(description):
            return route_matches('跳至 Q004', description, allow_topic_exit=True,
                                 uncoded_when='否')

        for good in ('→ 结束该主题。', '→ 跳至 Q004', '→ 结束该主题（跳至 Q004）'):
            self.assertTrue(matches(good), good)
        for bad in ('→ 跳至 Q005 → 结束该主题', '→ 结束该主题（跳至 Q004-1）',
                    '→ 结束该主题（跳至 Q004 或跳至 Q005）'):
            self.assertFalse(matches(bad), bad)

    def test_scoped_uncoded_shared_options(self):
        r=fixture();a=r['questionnaire_evidence'][0]
        a['uncoded_options']['selection']='single'
        b=copy.deepcopy(a);b.update(evidence_id='q3',question_id='Q003',question_text='Another original.')
        b['display']['question_text']='您还拥有哪些物品？'
        r['questionnaire_evidence'].append(b)
        text=copy_text()+'Q003 的选项与 Q001 相同。\n\n#### Q003\n您还拥有哪些物品？\n'
        self.check_both(text,r,True)
        for bad in [text.replace('- 苹果','- 橙子'),text.replace('- None 没有\n',''),
                    text.replace('- 苹果\n- None 没有','- None 没有\n- 苹果'),
                    text.replace('Q003 的选项与 Q001','Q003 的选项与 Q999')]:
            with self.subTest(bad=bad): self.check_both(bad,r,False)
        changed=copy.deepcopy(r);changed['questionnaire_evidence'][1]['display']['options'][0]['label']='橙子'
        self.check_both(text,changed,False)
        for change in (lambda q:q.pop('uncoded_options'),
                       lambda q:q['uncoded_options'].update(selection='multiple'),
                       lambda q:q['display']['options'].pop()):
            changed=copy.deepcopy(r);change(changed['questionnaire_evidence'][0])
            self.check_both(text,changed,False)
        # The reference cannot borrow another period's or module's first question.
        self.check_both(text.replace('#### Q003','### 2013 年\n问卷说明。\n\n#### Q003'),r,False)
        moved=copy.deepcopy(r);moved['questionnaire_evidence'][0]['periods']=['2013']
        self.check_both(text,moved,False)
        grouped=('## 问卷\n### 甲组\n#### 2011 年\n##### 问卷设计\n说明。\n'
                 '##### Q001\n您拥有下列物品吗？\n- 苹果\n- None 没有\n'
                 'Q003 的选项与 Q001 相同。\n'
                 '### 乙组\n#### 2011 年\n##### 问卷设计\n说明。\n'
                 '##### Q003\n您还拥有哪些物品？\n')
        self.check_both(grouped,r,False)
        jumping=copy.deepcopy(r);jumping['questionnaire_evidence'][1].update(
            skip_logic_status='recorded',skip_logic=[{'when':'item_a','destination':'Q009'}])
        self.check_both(text,jumping,False)

    def test_ordinary_codes_unchanged(self):
        item=fixture()['questionnaire_evidence'][0];item.pop('uncoded_options')
        self.assertEqual(original_option_comparison(item,[{'value':'01','label':'是'},
                         {'value':'2','label':'否'}]),['01 是','2 否'])

    def test_following_uncoded_options_compare_each_target(self):
        r=fixture();a=r['questionnaire_evidence'][0]
        a['uncoded_options']['selection']='single'
        for qid,stem in [('Q003','您还拥有哪些物品？'),('Q009','另一处拥有哪些物品？')]:
            later=copy.deepcopy(a)
            later.update(evidence_id=qid,question_id=qid,question_text='Another original.')
            later['display']['question_text']=stem
            r['questionnaire_evidence'].append(later)
        short='下列题目选项与 Q001 相同。'
        text=copy_text()+short+'\n\n#### Q003\n您还拥有哪些物品？\n\n#### Q009\n另一处拥有哪些物品？\n'
        self.check_both(text,r,True)
        self.assertEqual(markup(text).count(short),1)
        for target in (1,2):
            for change in ('label','count','order','selection','codes','uncoded_evidence','jump'):
                changed=copy.deepcopy(r);q=changed['questionnaire_evidence'][target]
                if change=='label': q['display']['options'][0]['label']='橙子'
                elif change=='count':
                    q['options'].pop();q['display']['options'].pop()
                elif change=='order':
                    q['options'].reverse();q['display']['options'].reverse()
                elif change=='selection': q['uncoded_options']['selection']='multiple'
                elif change=='codes': q['options'][0]['original_code']='1'
                elif change=='uncoded_evidence': q['uncoded_options']['evidence']=''
                else: q.update(skip_logic_status='recorded',skip_logic=[{'when':'item_a','destination':'Q099'}])
                with self.subTest(target=target,change=change): self.check_both(text,changed,False)
        for bad in (text.replace('Q001 相同','Q009 相同'),
                    text.replace('- 苹果\n- None 没有\n',''),
                    text.replace('#### Q003','### 2013 年\n问卷说明。\n\n#### Q003')):
            self.check_both(bad,r,False)
        # A distinct later set keeps its own rows and the named subset form.
        partial=copy.deepcopy(r)
        partial['questionnaire_evidence'][-1]['display']['options'][0]['label']='橙子'
        explicit=text.replace(short,'Q003 的选项与 Q001 相同。')+'- 橙子\n- None 没有\n'
        self.check_both(explicit,partial,True)
        self.check_both(text,partial,False)


if __name__=='__main__': unittest.main()
