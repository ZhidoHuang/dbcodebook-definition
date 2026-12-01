"""Wave aliases preserve per-period identity, codes, and jump targets."""
import copy
from test_questionnaire_year_aliases import TEXT, RECORD, check
from questionnaire_groups import question_identifiers, question_matches, period_keys
from check_reader_copy import route_matches

text=TEXT.replace('2001–2004 年','Wave 4–7').replace('2001–2002 年','Wave 4–5').replace('2003–2004 年','Wave 6–7')
record=copy.deepcopy(RECORD)
for item in record['questionnaire_evidence']:
    item['periods']=['Wave '+str(int(item['periods'][0])-1997)]
check(text,record)
for separator in ['、', ', ', '，']:
    label = 'Wave 4' + separator + separator.join(['5', '6', '7'])
    assert period_keys(label) == ['wave4', 'wave5', 'wave6', 'wave7']
    check(text.replace('Wave 4–7', label), record)
    check(text.replace('Wave 4–7', 'Wave 4' + separator + '7'), record, good=False)
assert period_keys('Wave 2、4') == ['wave2', 'wave4']
assert period_keys('Wave 2–3、5') == ['wave2', 'wave3', 'wave5']
assert question_identifiers('37（Wave 2、4）／41（Wave 3）', 'Wave 4') == ['37']
assert not question_matches('37（Wave 2、4）／41（Wave 3）', '37', 'Wave 3')
# Years, registered multi-year cycles, and separate scopes never inherit Wave.
assert period_keys('2011、2015') == ['2011', '2015']
assert period_keys('2017–2018，2021–2023', ['2017-2018','2021-2023']) == ['20172018','20212023']
assert period_keys('Wave 2、2021、4') == ['wave2', '2021', '4']
assert period_keys('Wave 2、2017–2018、4', ['2017-2018']) == ['wave2','20172018','4']
assert period_keys('Wave 2；4') == ['wave2', '4']
for bad in ['Wave 2、2', 'Wave 2, 0', 'Wave 2，101', 'Wave 4–2', 'Wave 0–2']:
    try: period_keys(bad)
    except ValueError: pass
    else: raise AssertionError(bad)
assert question_identifiers('37（Wave 4–5）／41（Wave 6–7）','Wave 6') == ['41']
assert question_matches('37（Wave 4）／41（Wave 5）','41','Wave 5')
assert not question_matches('37（Wave 4）／41（Wave 5）','41','Wave 4')
assert route_matches('第 47 题','跳至43（Wave 4）／47（Wave 5）','Wave 5')
assert not route_matches('第 47 题','跳至43（Wave 4）／47（Wave 5）','Wave 4')
for bad in [text.replace('Wave 4–7','Wave 4–8'),text.replace('Q4（Wave 6–7','Q4（Wave 5–7'),text.replace('Q4（Wave 6–7','Q40（Wave 6–7'),text.replace('①、②','①、③')]:
    check(bad,record,good=False)
for title in ['37（Wave 4–5）／41（Wave 5–6）','37（Wave 4）／41（未知）']:
    try:question_identifiers(title)
    except ValueError:pass
    else:raise AssertionError(title)
print('QUESTIONNAIRE_WAVE_ALIASES_PASS: writing/rendering gates, scoped codes/routes, overlap/unverified periods and wrong IDs rejected')
