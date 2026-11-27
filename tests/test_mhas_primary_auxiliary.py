"""Synthetic contracts only; no MHAS observations or topic formula execution."""
import ast, copy, csv, json, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
fallback=os.environ.get('DBCODEBOOK_DEFINITION_REFERENCE_ROOT')
if fallback:sys.path.insert(0,str(Path(fallback)/'scripts'))
sys.path.insert(0,str(ROOT/'scripts'))
from mhas_primary_auxiliary import (FIXED,IDENTITY,CORE,PRIMARY,PRIMARY_FILE,AUXILIARY_FILE,
 validate_record,load_lookup,validate_analysis,parse_r_literal)
from mhas_export_contract import raw_files,validate_package
from mhas_scoped_selection import build_raw,validate_action
from check_definition_source_record import validate_render_identity_contract
from check_definition_output import check_identity_values

FIXTURE_HOME=Path(os.environ.get('MHAS_AUX_FIXTURES',tempfile.gettempdir()))
FIXTURE_HOME.mkdir(parents=True,exist_ok=True)
tempfile.tempdir=str(FIXTURE_HOME)

def csvwrite(path,header,rows):
 with path.open('w',encoding='utf8',newline='') as f:csv.writer(f).writerows([header,*rows])

def fixture(directory):
 directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
 core=[('sexo','2001','sex'),('edad','2001','age'),('a1','2003','sex'),('aa1','2003','sex'),('a2','2003','age'),('sex_12','2012','sex'),('age_12','2012','age')]
 physical=[('l4',['2001','2003'],'height_1'),('estatu1_12',['2012'],'height_2'),('ma_q7_16',['2016'],'height_3')]
 bindings=[{'source_identity':v+' ('+CORE+')','alias':'aux_'+v,'business_periods':[p],'purpose':role} for v,p,role in core]
 plan=copy.deepcopy(FIXED);plan.update(primary_identity_columns=IDENTITY.copy(),auxiliary_bindings=bindings)
 record={'database':'MHAS','analysis_unit':'person_period','dbcodebook_url':'http://localhost/home/mhas/',
  'mhas_primary_auxiliary':plan,'source_groups':[],'mhas_selection':{'mode':'raw_columns','dictionary_sha256':'a'*64,'inputs':[]}}
 book=[]
 for raw,periods,alias,file in [(v,ps,a,PRIMARY) for v,ps,a in physical]+[(v,[p],'aux_'+v,CORE) for v,p,_ in core]:
  identity=raw+' ('+file+')'
  record['source_groups'].append({'group_id':alias,'periods':periods,'source_identities':[identity],'raw_variables':[alias]})
  base='sex' if raw=='sex_12' else 'age' if raw=='age_12' else raw
  record['mhas_selection']['inputs'].append({'variable_id':base+'_'+file,'file':file,'available_periods':periods,
   'available_bindings':{p:raw for p in periods},'period_bindings':{p:raw for p in periods},'aliases':{raw:alias}})
  book.append([identity,alias,'uniqPersonID'])
 primary=[['2012|00007|01','2012','00007','01','','','','','',155,''],
  ['2001|00007|1','2001','','','','','00007','1',150,'',''],
  ['2003|00007|00|2','2003','00007','','00','2','','',152,'',''],
  ['2016|00007|01','2016','00007','01','','','','','','',156],
  ['2003|00099|00|1','2003','00099','','00','1','','',151,'',''],
  ['2012|00008|02','2012','00008','02','','','','','',157,'']]
 aux=[['2001|00007|1','2001','','','','','00007','1','1.Male',65,'','','','',''],
  ['2003|00007|00|2','2003','00007','','00','2','','','','','2.Female','',67,'',''],
  ['2012|00007|01','2012','00007','01','','','','','','','','','',2,76],
  ['2015|00007|01','2015','00007','01','','','','','','','','','','',''],
  ['2024|00888|01','2024','00888','01','','','','','','','','','','',''],
  ['2003|00555|00|1','2003','00555','','00','1','','','','','1.Male','',71,'',''],
  ['2012|00008|01','2012','00008','01','','','','','','','','','',1,80]]
 csvwrite(directory/PRIMARY_FILE,IDENTITY+[a for _,_,a in physical],primary)
 csvwrite(directory/AUXILIARY_FILE,IDENTITY+['aux_'+v for v,_,_ in core],aux)
 csvwrite(directory/'raw_codebook.csv',['Variable','newname','File type'],book)
 (directory/'definition_search_record.json').write_text(json.dumps(record),encoding='utf8')
 return record

def analysis(directory):
 with (directory/PRIMARY_FILE).open(encoding='utf8',newline='') as f:
  reader=csv.DictReader(f);data=list(reader)
 header=IDENTITY+['synthetic_result']
 return [header]+[[r[n] for n in IDENTITY]+[0] for r in data]

def rliteral(x):
 if isinstance(x,dict):return 'list('+','.join(k+'='+rliteral(v) for k,v in x.items())+')'
 if isinstance(x,list):return ('list(' if any(isinstance(v,dict) for v in x) else 'c(')+','.join(rliteral(v) for v in x)+')'
 if isinstance(x,int):return str(x)+'L'
 return json.dumps(x)

class AuxiliaryContract(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='mhas_aux_test_',dir=FIXTURE_HOME)
  self.root=Path(self.temp.name);self.record=fixture(self.root)
  self.members=[PRIMARY_FILE,AUXILIARY_FILE]
  self.aliases=[g['raw_variables'][0] for g in self.record['source_groups']]
 def tearDown(self):self.temp.cleanup()
 def mutate(self,name,fn):
  p=self.root/name
  with p.open(encoding='utf8',newline='') as f:rows=list(csv.reader(f))
  fn(rows);csvwrite(p,rows[0],rows[1:])
 def check(self,record=None):return validate_package(self.root,self.members,self.aliases,self.record if record is None else record)
 def test_r_companion_uses_same_source_bound_fixture(self):
  # run_all.ps1 exports configured RSCRIPT before discovering every Python test.
  # Like the existing semantic raw-reader tests, missing R is a failure, not a skip.
  rscript=os.environ.get('RSCRIPT') or shutil.which('Rscript')
  if not rscript:
   raise RuntimeError('Rscript is required for MHAS primary/auxiliary validation')
  active_root=Path(fallback).resolve() if fallback else ROOT
  report_path=self.root/'r_primary_auxiliary_report.json'
  command=[rscript,'--vanilla','--encoding=UTF-8',
   str(active_root/'tests/test_mhas_primary_auxiliary.R'),
   str(active_root),str(self.root),str(report_path)]
  env=os.environ.copy()
  for name in ('LC_ALL','LANG','LC_CTYPE'):env.pop(name,None)
  result=subprocess.run(command,cwd=self.root,env=env,capture_output=True,text=True,
   encoding='utf8',errors='replace',timeout=120)
  self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
  report=json.loads(report_path.read_text(encoding='utf8'))
  self.assertTrue(report.get('ok'),report)
  self.assertGreater(report.get('tests',0),0)
  self.assertEqual(report.get('passed'),report['tests'])
  self.assertEqual(report.get('failed'),0)
  self.assertEqual(len(report.get('cases',[])),report['tests'])
  self.assertTrue(all(case.get('ok') is True for case in report['cases']))
  AuxiliaryContract.r_companion_result={'command':command,'report':report}
 def test_both_native_files_independently_validated(self):
  fact=self.check();self.assertEqual(fact['rows'],6);self.assertEqual(fact['transport_rows'],13)
  self.assertEqual(set(fact['files']),set(self.members));self.assertEqual(raw_files(self.root,self.record)[0].name,PRIMARY_FILE)
 def test_exact_same_year_indices_and_unmatched_na(self):
  lookup=load_lookup(self.root,self.record)
  self.assertEqual(lookup['auxiliary_index'],[2,0,1,None,None,None])
  self.assertEqual(lookup['matched_rows'],3);self.assertEqual(lookup['unmatched_rows'],3)
 def test_2016_never_uses_same_person_2015(self):
  self.assertIsNone(load_lookup(self.root,self.record)['auxiliary_index'][3])
 def test_different_person_same_household_never_matches(self):
  self.assertIsNone(load_lookup(self.root,self.record)['auxiliary_index'][5])
 def test_primary_rows_and_original_order_preserved(self):
  rows=analysis(self.root);fact=validate_analysis(self.root,rows,rows[0],self.record)
  self.assertEqual(fact['rows'],6);self.assertTrue(fact['all_primary_rows_preserved_in_order'])
 def test_no_optin_still_rejects_mixed_package(self):
  with self.assertRaises(ValueError):validate_package(self.root,self.members,self.aliases)
 def test_no_optin_does_not_silently_reduce_analysis_union(self):
  rows=analysis(self.root);checks=[]
  check_identity_values(self.root/PRIMARY_FILE,rows[0],rows,rows[0],checks,'mhas',raw_paths=[self.root/n for n in self.members])
  self.assertTrue(any(not x['ok'] for x in checks))
 def test_output_checker_accepts_explicit_main_scope(self):
  rows=analysis(self.root);checks=[]
  check_identity_values(self.root/PRIMARY_FILE,rows[0],rows,rows[0],checks,'mhas',raw_paths=[self.root/n for n in self.members],source_record=self.record)
  self.assertTrue(checks);self.assertTrue(all(x['ok'] for x in checks))
 def test_duplicate_auxiliary_key_is_error_not_first_match(self):
  self.mutate(AUXILIARY_FILE,lambda rows:rows.append(rows[1].copy()))
  with self.assertRaises(ValueError):load_lookup(self.root,self.record)
 def test_duplicate_main_key_is_error(self):
  self.mutate(PRIMARY_FILE,lambda rows:rows.append(rows[1].copy()))
  with self.assertRaises(ValueError):load_lookup(self.root,self.record)
 def test_default_components_must_match_own_id(self):
  self.mutate(AUXILIARY_FILE,lambda rows:rows[1].__setitem__(7,'2'))
  with self.assertRaises(ValueError):load_lookup(self.root,self.record)
 def test_auxiliary_values_outside_bound_period_are_error(self):
  self.mutate(AUXILIARY_FILE,lambda rows:rows[4].__setitem__(8,'1.Male'))
  with self.assertRaises(ValueError):load_lookup(self.root,self.record)
 def test_main_row_reorder_is_error(self):
  rows=analysis(self.root);rows[1],rows[2]=rows[2],rows[1]
  with self.assertRaises(ValueError):validate_analysis(self.root,rows,rows[0],self.record)
 def test_drop_unmatched_primary_is_error(self):
  rows=analysis(self.root);rows.pop()
  with self.assertRaises(ValueError):validate_analysis(self.root,rows,rows[0],self.record)
 def test_append_auxiliary_only_row_is_error(self):
  rows=analysis(self.root);rows.append(['2024|00888|01','2024','00888','01','','','','',0])
  with self.assertRaises(ValueError):validate_analysis(self.root,rows,rows[0],self.record)
 def test_leading_zero_loss_is_error(self):
  rows=analysis(self.root);rows[1][2]='7'
  with self.assertRaises(ValueError):validate_analysis(self.root,rows,rows[0],self.record)
 def test_nonblank_identity_numeric_cell_is_error(self):
  rows=analysis(self.root);rows[2][7]=1
  with self.assertRaises(ValueError):validate_analysis(self.root,rows,rows[0],self.record)
 def test_main_blank_identity_excel_missing_is_preserved(self):
  rows=analysis(self.root)
  rows[1]=[None if x=='' else x for x in rows[1]]
  self.assertEqual(validate_analysis(self.root,rows,rows[0],self.record)['rows'],6)
 def test_unknown_module_or_future_bridge_policy_is_error(self):
  for key,value in [('auxiliary_file','raw_data_OTHER.csv'),('join_periods',['2001','2003','2012','2016']),('primary_rows','matched_only')]:
   r=copy.deepcopy(self.record);r['mhas_primary_auxiliary'][key]=value
   with self.assertRaises(ValueError):validate_record(r)
 def test_module_union_conflicts_with_auxiliary_contract(self):
  r=copy.deepcopy(self.record);r['mhas_analysis_scope']={CORE:{'analysis_periods':['2001'],'result_variables':['any']}}
  with self.assertRaises(ValueError):validate_record(r)
 def test_binding_alias_must_match_settled_sources(self):
  r=copy.deepcopy(self.record);r['mhas_primary_auxiliary']['auxiliary_bindings'][0]['alias']='unbound'
  with self.assertRaises(ValueError):validate_record(r)
 def test_binding_business_period_must_match_selection(self):
  r=copy.deepcopy(self.record);r['mhas_primary_auxiliary']['auxiliary_bindings'][0]['business_periods']=['2012']
  with self.assertRaises(ValueError):validate_record(r)
 def test_auxiliary_alias_cannot_replace_original_identity(self):
  r=copy.deepcopy(self.record);b=r['mhas_primary_auxiliary']['auxiliary_bindings'][0];old=b['alias'];b['alias']='ID'
  for g in r['source_groups']:
   if g['raw_variables']==[old]:g['raw_variables']=['ID']
  for i in r['mhas_selection']['inputs']:
   for raw,alias in list(i['aliases'].items()):
    if alias==old:i['aliases'][raw]='ID'
  with self.assertRaises(ValueError):validate_record(r)
 def test_auxiliary_count_is_not_topic_specific(self):
  r=copy.deepcopy(self.record)
  keep={b['source_identity'] for b in r['mhas_primary_auxiliary']['auxiliary_bindings'] if b['business_periods']==['2012']}
  r['mhas_primary_auxiliary']['auxiliary_bindings']=[b for b in r['mhas_primary_auxiliary']['auxiliary_bindings'] if b['source_identity'] in keep]
  r['source_groups']=[g for g in r['source_groups'] if not g['source_identities'][0].endswith(' ('+CORE+')') or g['source_identities'][0] in keep]
  r['mhas_selection']['inputs']=[i for i in r['mhas_selection']['inputs'] if i['file']!=CORE or set(i['period_bindings'])=={'2012'}]
  self.assertEqual(len(validate_record(r)['auxiliary_bindings']),2)
 def test_raw_selector_snapshot_keeps_contract_and_rejects_tampering(self):
  action=build_raw(self.record,self.record['dbcodebook_url']);validate_action(action)
  self.assertEqual(action['source_record']['mhas_primary_auxiliary'],self.record['mhas_primary_auxiliary'])
  altered=copy.deepcopy(action);altered['source_record']['mhas_primary_auxiliary']['unmatched_primary']='drop'
  with self.assertRaises(ValueError):validate_action(altered)
 def test_standalone_renderer_requires_matching_literal(self):
  text='render_definition_bundle(mhas_primary_auxiliary='+rliteral(self.record['mhas_primary_auxiliary'])+')'
  validate_render_identity_contract(text,self.record,'MHAS')
  with self.assertRaises(ValueError):validate_render_identity_contract('render_definition_bundle()',self.record,'MHAS')
 def test_renderer_does_not_accept_executable_contract_expression(self):
  with self.assertRaises(ValueError):parse_r_literal('system("never_execute")')
 def test_renderer_requires_bound_contract_when_argument_present(self):
  record=copy.deepcopy(self.record);record.pop('mhas_primary_auxiliary')
  with self.assertRaises(ValueError):validate_render_identity_contract('render_definition_bundle(mhas_primary_auxiliary=list())',record,'MHAS')
 def test_archive_receiver_requires_and_accepts_same_selection(self):
  from recover_dbcodebook_export import inspect_archive
  archive=self.root/'synthetic.zip'
  with zipfile.ZipFile(archive,'w') as z:
   for name in self.members+['raw_codebook.csv']:z.write(self.root/name,name)
  with self.assertRaises(ValueError):inspect_archive(archive,self.aliases,'mhas')
  got=inspect_archive(archive,self.aliases,'mhas',selection=build_raw(self.record,self.record['dbcodebook_url']))
  self.assertEqual(set(got['data']),set(self.members))
 def test_download_watcher_binds_saved_contract(self):
  from recover_dbcodebook_export import wait_for_download
  action=build_raw(self.record,self.record['dbcodebook_url'])
  baseline={'directory':str(self.root.resolve()),'expected_vars':self.aliases,'database':'mhas','mhas_selection':action,'files':{},'partial_files':{}}
  with self.assertRaises(ValueError):wait_for_download(self.root,baseline,self.aliases,0,database='mhas',selection=None)
 def test_changed_dictionary_source_alias_pair_is_error(self):
  self.mutate('raw_codebook.csv',lambda rows:rows[4].__setitem__(0,'other ('+CORE+')'))
  with self.assertRaises(ValueError):load_lookup(self.root,self.record)
 def test_extra_raw_file_is_error(self):
  (self.root/'raw_data_OTHER.csv').write_text('ID,Wave_id\n',encoding='utf8')
  with self.assertRaises(ValueError):load_lookup(self.root,self.record)

if __name__=='__main__':
 base=Path(os.environ.get('MHAS_AUX_BASE_FIXTURE',str(FIXTURE_HOME/'base')))
 fixture(base)
 for p in (ROOT/'scripts').glob('*.py'):ast.parse(p.read_text('utf-8-sig'))
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(AuxiliaryContract))
 report={'scope':'synthetic_contract_only','tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
  'ok':result.wasSuccessful(),'new_raw_read':False,'shared_applied':False,
  'r_companion':getattr(AuxiliaryContract,'r_companion_result',None),
  'failed_cases':[str(test) for test,_ in result.failures+result.errors]}
 if os.environ.get('MHAS_AUX_TEST_REPORT'):Path(os.environ['MHAS_AUX_TEST_REPORT']).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps(report,ensure_ascii=False));sys.exit(0 if result.wasSuccessful() else 1)
