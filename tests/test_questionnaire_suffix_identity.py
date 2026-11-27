"""Distinct suffix questions coexist; only unambiguous short references alias."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_reader_copy import read_questionnaire_copy
from questionnaire_display import (referenced_options, shared_question_info, referenced_jump_options,
    display_answers, _question_alias, _question_alias_map)


class SuffixIdentityTests(unittest.TestCase):
    def test_distinct_smoking_questions_in_same_period(self):
        text = ('### 吸烟\n#### 2020 年\n##### 问卷设计\n按当前或戒烟前分别询问。\n'
                '##### DA050_1\n现在每天吸多少支？\n'
                '##### DA050_2\n戒烟前每天吸多少支？\n')
        period = next(iter(read_questionnaire_copy(text).values()))
        self.assertEqual([q['id'] for q in period['questions']], ['DA050_1', 'DA050_2'])

    def test_full_suffix_reference_preserves_distinct_options(self):
        entries = [('DA061', ['1 当前', '2 戒烟'], ''),
                   ('DA061_W3', ['1 过去', '2 戒烟', '3 从未'],
                    'DA061_W4 的选项与 DA061_W3 相同。'), ('DA061_W4', [], '')]
        self.assertEqual(referenced_options('', 'DA061_W4', entries), entries[1][1])
        self.assertEqual(referenced_options('', 'DA061', entries), [])
        self.assertEqual(referenced_jump_options('DA061_W4', entries), [])

    def test_unique_short_reference_survives_other_collisions(self):
        entries = [('DA050_1', [], ''), ('DA050_2', [], ''),
                   ('DN004_CountryOfBirth', ['1 是', '5 否'],
                    'DN007 的选项与 DN004 相同。'), ('DN007_Citizenship', [], '')]
        self.assertEqual(referenced_options('', 'DN007_Citizenship', entries), ['1 是', '5 否'])
        design = '共同选项（DA050_1）：1=当前；2=不吸烟。'
        self.assertEqual(shared_question_info(design, 'DA050_1', ['DA050_1', 'DA050_2'])[0],
                         ['1 当前', '2 不吸烟'])
        self.assertEqual(shared_question_info(design, 'DA050_2', ['DA050_1', 'DA050_2'])[0], [])

    def test_duplicate_full_id_still_rejected(self):
        with self.assertRaisesRegex(ValueError, 'duplicate questionnaire question ids'):
            referenced_options('', 'DA050_1', [('DA050_1', [], ''), ('DA050_1', [], '')])


    @staticmethod
    def self_entry(question_id='PH013_'):
        return {'question_id': question_id, 'options': [],
                'skip_logic': [{'when': 'MN101_Longitudinal = 0',
                    'destination': question_id, 'kind': 'entry_condition',
                    'evidence': 'SHARE Wave2 actual PH013_ first-interview entry condition.'}],
                'display': {'skip_logic': [{'source_index': 0,
                    'when': 'MN101_Longitudinal = 0（当期首次个人访谈）',
                    'destination': '进入 ' + question_id, 'presentation': 'entry_condition',
                    'presentation_reason': '保留进入本题的条件，不作为题内跳转。'}]}}

    def test_trailing_underscore_self_entry_preserves_original_id(self):
        item = self.self_entry()
        self.assertEqual(display_answers(item, {})[1], [])
        self.assertEqual(item['question_id'], 'PH013_')
        self.assertEqual(item['skip_logic'][0]['destination'], 'PH013_')
        self.assertEqual(item['display']['skip_logic'][0]['destination'], '进入 PH013_')
        self.assertEqual(item['display']['skip_logic'][0]['source_index'], 0)

    def test_trailing_underscore_normalizes_only_internal_alias(self):
        self.assertEqual(_question_alias('PH013_'), 'PH013')
        self.assertEqual(_question_alias('PH013'), 'PH013')
        self.assertEqual(_question_alias('PH013_HowTall'), 'PH013')
        self.assertEqual(_question_alias('PH0130_'), 'PH0130')

    def test_existing_text_suffix_self_entry_unchanged(self):
        self.assertEqual(display_answers(self.self_entry('PH013_HowTall'), {})[1], [])

    def test_existing_bare_id_self_entry_unchanged(self):
        self.assertEqual(display_answers(self.self_entry('PH013'), {})[1], [])

    def test_self_entry_wrong_original_question_is_rejected(self):
        item = self.self_entry()
        item['question_id'] = 'PH012_'
        with self.assertRaisesRegex(ValueError, 'entry_condition'):
            display_answers(item, {})

    def test_self_entry_wrong_original_and_display_destination_is_rejected(self):
        item = self.self_entry()
        item['skip_logic'][0]['destination'] = 'PH014_'
        item['display']['skip_logic'][0]['destination'] = '进入 PH014_'
        with self.assertRaisesRegex(ValueError, 'entry_condition'):
            display_answers(item, {})

    def test_self_entry_display_destination_mismatch_is_rejected(self):
        item = self.self_entry()
        item['display']['skip_logic'][0]['destination'] = '进入 PH014_'
        with self.assertRaisesRegex(ValueError, 'changes destination question id'):
            display_answers(item, {})

    def test_self_entry_similar_number_and_prefix_are_rejected(self):
        for wrong in ['PH0130_', 'PH0131_', 'XPH013_']:
            with self.subTest(destination=wrong):
                item = self.self_entry()
                item['skip_logic'][0]['destination'] = wrong
                item['display']['skip_logic'][0]['destination'] = '进入 ' + wrong
                with self.assertRaisesRegex(ValueError, 'entry_condition'):
                    display_answers(item, {})

    def test_self_entry_wrong_source_index_is_still_rejected(self):
        item = self.self_entry()
        item['display']['skip_logic'][0]['source_index'] = 1
        with self.assertRaisesRegex(ValueError, 'source_index'):
            display_answers(item, {})

    def test_self_entry_wrong_trigger_is_still_rejected(self):
        item = self.self_entry()
        item['display']['skip_logic'][0]['when'] = 'MN102_Longitudinal = 0（首次个人访谈）'
        with self.assertRaisesRegex(ValueError, 'trigger question/flag id'):
            display_answers(item, {})

    def test_same_group_trailing_and_text_suffix_are_not_collapsed(self):
        identifiers = ['PH013_', 'PH013_HowTall', 'DN007_Citizenship']
        aliases = _question_alias_map(identifiers)
        self.assertEqual(aliases['PH013_'], 'PH013_')
        self.assertEqual(aliases['PH013_HowTall'], 'PH013_HowTall')
        self.assertEqual(aliases['DN007_Citizenship'], 'DN007')

    def test_same_group_ambiguous_short_reference_is_rejected(self):
        entries = [('PH013_', ['1 是', '5 否'],
                    'DN007 的选项与 PH013 相同。'),
                   ('PH013_HowTall', ['1 当前', '5 过去'], ''),
                   ('DN007', [], '')]
        with self.assertRaises(ValueError):
            referenced_options('', 'DN007', entries)

    def test_same_group_full_reference_retains_correct_source(self):
        entries = [('PH013_', ['1 是', '5 否'],
                    'DN007 的选项与 PH013_ 相同。'),
                   ('PH013_HowTall', ['1 当前', '5 过去'], ''),
                   ('DN007', [], '')]
        self.assertEqual(referenced_options('', 'DN007', entries), ['1 是', '5 否'])


if __name__ == '__main__':
    unittest.main()
