"""CHARLS archival years permit only source-derived, fully retained identities."""
from copy import deepcopy
from pathlib import Path
import csv, json, sys, tempfile
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from check_definition_output import check_identity_values
from check_definition_source_record import analysis_identity_contract
from exploration_handoff import plan_hash
from source_record_binding import research_record

MAPPING = {'kind':'charls_archival_interview_year', 'source_identity':'iyear (sample information)',
           'source_period':'2023', 'year_column':'iyear_sample', 'periods':['2021','2022','2023']}
RECORD = {'database':'CHARLS', 'analysis_period_mapping':MAPPING, 'source_groups':[
    {'source_identities':['iyear (sample information)'], 'raw_variables':['iyear_sample'], 'periods':['2018','2023']}]}
HEADER = ['ID','id','year','iyear_sample']
RAW = [['a_2023','a','2023','2021'], ['b_2023','b','2023','2022'],
       ['c_2023','c','2023','2023'], ['a_2021','a','2021','']]
ANALYSIS = [['ID','id','year'], ['a_2021','a','2021'], ['b_2022','b','2022'],
            ['c_2023','c','2023'], ['a_2023','a','2023'], ['b_2023','b','2023']]

def write_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as f: csv.writer(f).writerows(rows)

def run(path, rows, record=RECORD, db='charls'):
    results=[]
    check_identity_values(path, HEADER, rows, rows[0], results, db, source_record=record)
    return all(r['ok'] for r in results)

with tempfile.TemporaryDirectory() as folder:
    d=Path(folder); raw=d/'raw_data.csv'; cb=d/'raw_codebook.csv'
    write_csv(raw,[HEADER,*RAW]); write_csv(cb,[['Variable','File type','newname'],['iyear (sample information)','uniqID','iyear_sample']])
    assert run(raw, ANALYSIS)
    assert not run(raw, ANALYSIS, None)
    for bad in [[ANALYSIS[0], *ANALYSIS[2:]], ANALYSIS+[ANALYSIS[2]],
                [*ANALYSIS[:2], ['z_2022','z','2022'], *ANALYSIS[3:]],
                [*ANALYSIS[:2], ['b_2022','b','2021'], *ANALYSIS[3:]],
                [*ANALYSIS[:2], ['fake','b','2022'], *ANALYSIS[3:]]]:
        assert not run(raw,bad)
    for key, val in [('source_identity','other (file)'),('year_column','other'),('source_period','2022'),('periods',['2021','2023']),('periods',['0000','2021','2022','2023']),('source_period','0000')]:
        bad=deepcopy(RECORD); bad['analysis_period_mapping'][key]=val
        assert not run(raw, ANALYSIS, bad)
    bad=deepcopy(RECORD); bad['source_groups'][0]['periods']=['2018']
    assert not run(raw, ANALYSIS, bad)
    assert not run(raw, ANALYSIS, RECORD, 'elsa')
    write_csv(cb,[['Variable','File type','newname'],['other (file)','uniqID','iyear_sample']])
    assert not run(raw,ANALYSIS)
    write_csv(cb,[['Variable','File type','newname'],['iyear (sample information)','uniqID','iyear_sample']])
    for row in [['b_2023','b','2023','2021'],['wrong','b','2023','2022'],['z_2023','z','2023','2024']]:
        write_csv(raw,[HEADER,*RAW,row]); assert not run(raw,ANALYSIS)
    write_csv(raw,[HEADER,*RAW]); assert run(raw,[ANALYSIS[0], ['a_2023','a','2023']], None)
    source=d/'source.json'; source.write_text(json.dumps(RECORD),encoding='utf-8')
    before=plan_hash(source,2); changed=deepcopy(RECORD); changed['analysis_period_mapping']['periods'].pop()
    source.write_text(json.dumps(changed),encoding='utf-8')
    assert before != plan_hash(source,2) and research_record(RECORD) != research_record(changed)
print('CHARLS archival period mapping tests passed')
