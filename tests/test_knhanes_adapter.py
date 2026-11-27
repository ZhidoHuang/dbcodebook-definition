import pathlib,sys,csv,json,zipfile,tempfile,importlib.util,unittest,copy,subprocess,hashlib
sys.dont_write_bytecode=True
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import knhanes_export as k
import recover_dbcodebook_export as recover
import prepare_source_selection as select
import check_definition_output as output
from unittest.mock import patch

class Contract(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.r=pathlib.Path(self.temp.name)
  self.cb=[['sex (Core data)','성별','性别','uniqID','s'],['n_amt (Dietary recall detail)','量','量','reID','n']]
  self.reg=[['2007_001','001','2007','1'],['2008_001','001','2008','2']]
  self.rep=[['1','2007_001','001','2007','4'],['2','2007_001','001','2007','5']]
  self.members=['raw_data.csv','raw_data_Dietary_recall_detail.csv']
  self.write()
 def tearDown(self):self.temp.cleanup()
 def csv(self,name,header,rows):
  with (self.r/name).open('w',encoding='utf-8-sig',newline='') as f:csv.writer(f).writerows([header,*rows])
 def write(self):
  self.csv('raw_codebook.csv',k.CODEBOOK_COLUMNS,self.cb)
  self.csv('raw_data.csv',k.IDENTIFIERS+('s',),self.reg)
  self.csv(self.members[1],('RowIndex',*k.IDENTIFIERS,'n'),self.rep)
 def check(self):return k.validate_bundle(self.r,self.members,['s','n'],{'s':'sex (Core data)','n':'n_amt (Dietary recall detail)'})
 def test_preserve_leading_zero_cross_year_and_repeat(self):
  report=self.check();self.assertEqual(report['data']['raw_data.csv']['unique_respondent_years'],2);self.assertEqual(report['data'][self.members[1]]['unique_respondent_years'],1)
 def test_letter_id(self):
  self.reg[0][:2]=['2007_A001','A001'];self.write();self.check()
 def test_duplicate_person_year_rejected(self):
  self.reg.append(self.reg[0]);self.write()
  with self.assertRaisesRegex(ValueError,'duplicate id-year'):self.check()
 def test_numeric_coercion_loss_rejected(self):
  self.reg[0][1]='1';self.write()
  with self.assertRaisesRegex(ValueError,'ID is not'):self.check()
 def test_unsupported_gap_year_rejected(self):
  self.reg[0][:3]=['2006_001','001','2006'];self.write()
  with self.assertRaisesRegex(ValueError,'unsupported year'):self.check()
 def test_unknown_file_not_assumed_unique(self):
  self.cb[0][0]='sex (Unverified future file)';self.write()
  with self.assertRaisesRegex(ValueError,'unknown source file'):k.validate_bundle(self.r,self.members,['s','n'])
 def test_wrong_file_type_rejected(self):
  self.cb[1][3]='uniqID';self.write()
  with self.assertRaisesRegex(ValueError,'File type'):self.check()
 def test_alias_in_wrong_member_rejected(self):
  self.csv('raw_data.csv',k.IDENTIFIERS+('n',),self.reg)
  with self.assertRaisesRegex(ValueError,'coverage'):self.check()
 def test_extra_file_rejected(self):
  with self.assertRaisesRegex(ValueError,'file set'):k.validate_bundle(self.r,self.members+['raw_data_other.csv'],['s','n'])
 def test_repeat_rowindex_rejected(self):
  self.rep[1][0]='1';self.write()
  with self.assertRaisesRegex(ValueError,'RowIndex'):self.check()
 def test_person_renderer_no_repeat_collapse(self):
  with self.assertRaisesRegex(ValueError,'prefix'):k.validate_person_frame(self.r/self.members[1])
 def test_full_source_identity_comparison(self):
  with self.assertRaisesRegex(ValueError,'settled selection'):k.validate_bundle(self.r,self.members,['s','n'],{'s':'sex (Other data)','n':'n_amt (Dietary recall detail)'})
 def test_alias_reserved_empty(self):
  for aliases in [['s',''],['s','ID']]:
   with self.assertRaises(ValueError):k.validate_bundle(self.r,self.members,aliases)
 def test_dict_scope_duplicate_and_missing_column(self):
  self.cb[1][0]=self.cb[0][0];self.cb[1][3]='uniqID';self.write()
  with self.assertRaisesRegex(ValueError,'duplicate source'):self.check()
 def test_recovery_explicit_dispatch_synthetic_zip(self):
  z=self.r/'synthetic_KNHANES.zip'
  with zipfile.ZipFile(z,'w') as f:
   for n in ['raw_codebook.csv',*self.members]:f.write(self.r/n,n)
  original=tempfile.TemporaryDirectory
  with patch.object(recover.tempfile,'TemporaryDirectory',side_effect=lambda **kw:original(dir=ROOT,prefix=kw.get('prefix',''))):report=recover.inspect_archive(z,['s','n'],'knhanes')
  self.assertEqual(report['data'][self.members[1]]['rows'],2)
 def test_output_identity_requires_all_columns(self):
  results=[];output.check_identity_values(self.r/'raw_data.csv',['ID','id','year','s'],[['year','s'],['2007','1']],['year','s'],results,'knhanes')
  self.assertTrue(any(x.get('ok') is False for x in results))
 def test_output_identity_rejects_numeric_string_key(self):
  results=[];header=['ID','id','year','s'];output.check_identity_values(self.r/'raw_data.csv',header,[header,['2007_001',1,2007,1]],header,results,'knhanes')
  self.assertTrue(any(x.get('ok') is False for x in results))
 def test_output_identity_valid_subset(self):
  results=[];header=['ID','id','year','s'];output.check_identity_values(self.r/'raw_data.csv',header,[header,['2007_001','001',2007,1]],header,results,'knhanes')
  self.assertFalse(any(x.get('ok') is False for x in results))
 def test_selection_ready_required_and_full_identity(self):
  action=select.build_record_action({'status':'READY','source_groups':[{'source_identities':['sex (Core data)'],'raw_variables':['s']}]},'http://test/home/knhanes/')
  self.assertEqual(action['input_text'],'sex (Core data)=s')
  with self.assertRaises(ValueError):select.build_record_action({'status':'DRAFT'},'http://test/home/knhanes/')

 def test_supported_integer_year_spellings(self):
  for year in k.YEARS:
   for value in [year,year+'.0',year+'.000',int(year),float(year)]:
    self.assertEqual(k.normalize_year(value),year)
 def test_year_normalizer_rejects_other_representations(self):
  for value in ['',None,True,'2006','2006.0','2008.5','2008.000.0','02008','+2008','2.008e3','NaN','Inf','2008.0000000000000001']:
   with self.subTest(value=value),self.assertRaises(ValueError):k.normalize_year(value)
 def test_decimal_year_transport_and_frame_keep_bytes(self):
  self.reg[0][2]='2007.0';self.reg[1][2]='2008.00'
  self.rep[0][3]='2007.00';self.rep[1][3]='2007.0';self.write()
  before={n:hashlib.sha256((self.r/n).read_bytes()).hexdigest() for n in self.members}
  self.check();self.assertEqual(k.validate_person_frame(self.r/'raw_data.csv')['rows'],2)
  self.assertEqual(before,{n:hashlib.sha256((self.r/n).read_bytes()).hexdigest() for n in self.members})
 def test_equivalent_year_duplicate_rejected(self):
  self.reg.append(['2007_001','001','2007.0','3']);self.write()
  with self.assertRaisesRegex(ValueError,'duplicate id-year'):self.check()
  with self.assertRaisesRegex(ValueError,'duplicate respondent-year'):k.validate_person_frame(self.r/'raw_data.csv')
 def test_decimal_year_cannot_change_ID(self):
  self.reg[0][:3]=['2007.0_001','001','2007.0'];self.write()
  with self.assertRaisesRegex(ValueError,'ID is not'):self.check()
 def test_decimal_gap_and_fraction_year_rejected(self):
  for value in ['2006.0','2008.5']:
   self.reg[0][2]=value;self.write()
   with self.assertRaisesRegex(ValueError,'unsupported year'):self.check()
   with self.assertRaisesRegex(ValueError,'unsupported year'):k.validate_person_frame(self.r/'raw_data.csv')
 def test_output_identity_year_representation(self):
  self.reg[0][2]='2007.0';self.write();header=['ID','id','year','s']
  for year in [2007,2007.0,'2007','2007.00']:
   results=[];output.check_identity_values(self.r/'raw_data.csv',header,[header,['2007_001','001',year,1]],header,results,'knhanes')
   self.assertFalse(any(x.get('ok') is False for x in results),results)
  for year in ['2006.0','2008.5']:
   results=[];output.check_identity_values(self.r/'raw_data.csv',header,[header,['2007_001','001',year,1]],header,results,'knhanes')
   self.assertTrue(any(x.get('ok') is False for x in results),results)
 def test_output_long_years_are_canonical_and_bounded(self):
  header=['ID','id','year'];results=[]
  self.assertFalse(output.check_long_table([header,['2007_001','001','2007'],['2007_001','001','2007.0']],header,results,'knhanes'))
  for year in ['2006.0','2008.5','2008.000.0']:
   results=[];self.assertFalse(output.check_long_table([header,['2007_001','001',year]],header,results,'knhanes'))
 def test_output_mixed_sample_year_representation(self):
  member='raw_data_Indoor_air_quality_special_release.csv'
  self.csv('raw_data.csv',k.IDENTIFIERS+('s',),[['2021_A001','A001','2021.0','1']])
  self.csv(member,k.IDENTIFIERS+('s',),[['2021_A001','A001','2021.00','2']])
  header=['sample_source','ID','id','year']
  rows=[header,['Core data','2021_A001','A001',2021],['Indoor air quality special release','2021_A001','A001','2021.000']]
  results=[];output.check_identity_values(self.r/'raw_data.csv',list(k.IDENTIFIERS),rows,header,results,'knhanes',raw_paths=[self.r/'raw_data.csv',self.r/member])
  self.assertFalse(any(x.get('ok') is False for x in results),results)
  rows[2][0]='Unknown sample';results=[]
  output.check_identity_values(self.r/'raw_data.csv',list(k.IDENTIFIERS),rows,header,results,'knhanes',raw_paths=[self.r/'raw_data.csv',self.r/member])
  self.assertTrue(any(x.get('ok') is False for x in results),results)

class StandalonePersonal(unittest.TestCase):
 csv=Contract.csv
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.r=pathlib.Path(self.temp.name)
  self.family='Indoor air quality special release'
  self.member='raw_data_Indoor_air_quality_special_release.csv'
  self.csv('raw_codebook.csv',k.CODEBOOK_COLUMNS,[['VOC_BMA ('+self.family+')','a','a','uniqID','voc']])
  self.rows=[['2021_A001','A001','2021','0.1'],['2021_0002','0002','2021','0.2']]
  self.csv(self.member,(*k.IDENTIFIERS,'voc'),self.rows)
 def tearDown(self):self.temp.cleanup()
 def test_named_unique_file_has_no_rowindex(self):
  report=k.validate_bundle(self.r,[self.member],['voc'])
  self.assertEqual(report['data'][self.member]['identity_columns'],list(k.IDENTIFIERS))
  self.assertEqual(k.person_raw_file(self.r,['voc']),self.r/self.member)
 def test_named_unique_duplicate_identity_rejected(self):
  self.csv(self.member,(*k.IDENTIFIERS,'voc'),self.rows+[self.rows[0]])
  with self.assertRaisesRegex(ValueError,'duplicate id-year'):k.person_raw_file(self.r,['voc'])
 def test_renaming_to_core_rejected(self):
  (self.r/self.member).rename(self.r/'raw_data.csv')
  with self.assertRaisesRegex(ValueError,'file set'):k.person_raw_file(self.r,['voc'])
 def test_alias_in_wrong_source_file_rejected(self):
  self.csv(self.member,(*k.IDENTIFIERS,'wrong'),self.rows)
  with self.assertRaisesRegex(ValueError,'coverage'):k.person_raw_file(self.r,['voc'])
 def test_wrong_source_identity_rejected(self):
  with self.assertRaisesRegex(ValueError,'settled selection'):
   k.validate_bundle(self.r,[self.member],['voc'],{'voc':'VOC_BMA (Core data)'})
 def test_fake_repeated_type_rejected(self):
  self.csv('raw_codebook.csv',k.CODEBOOK_COLUMNS,[['VOC_BMA ('+self.family+')','a','a','reID','voc']])
  with self.assertRaisesRegex(ValueError,'File type'):k.person_raw_file(self.r,['voc'])
 def test_mixed_core_special_preserves_sample_identity(self):
  self.csv('raw_codebook.csv',k.CODEBOOK_COLUMNS,[['VOC_BMA ('+self.family+')','a','a','uniqID','voc'],['sex (Core data)','s','s','uniqID','s']])
  self.csv('raw_data.csv',(*k.IDENTIFIERS,'s'),[['2021_A001','A001','2021','1']])
  report=k.validate_person_package(self.r,['voc','s'])
  self.assertEqual(set(report['data']),set(k.PERSON_SAMPLES))
  self.assertEqual(report['data']['raw_data.csv']['unit'],'respondent-year')
  with self.assertRaisesRegex(ValueError,'no single'):k.person_raw_file(self.r,['voc','s'])
  header=['sample_source','ID','id','year']
  rows=[header,['Core data','2021_A001','A001','2021'],[self.family,'2021_A001','A001','2021']]
  results=[]
  output.check_identity_values(self.r/'raw_data.csv',list(k.IDENTIFIERS),rows,header,results,'knhanes',
    raw_paths=[self.r/n for n in k.PERSON_SAMPLES])
  self.assertFalse(any(x.get('ok') is False for x in results))
  rows[2][0]='Unknown sample'
  results=[]
  output.check_identity_values(self.r/'raw_data.csv',list(k.IDENTIFIERS),rows,header,results,'knhanes',
    raw_paths=[self.r/n for n in k.PERSON_SAMPLES])
  self.assertTrue(any(x.get('ok') is False for x in results))
 def test_multiple_special_families_rejected(self):
  self.csv('raw_codebook.csv',k.CODEBOOK_COLUMNS,[['VOC_BMA ('+self.family+')','a','a','uniqID','voc'],['x (Cycle 7 oral special release)','x','x','uniqID','x']])
  with self.assertRaisesRegex(ValueError,'single source family'):k.person_raw_file(self.r,['voc','x'])
 def test_actual_repeated_member_not_personal(self):
  (self.r/self.member).unlink()
  self.csv('raw_codebook.csv',k.CODEBOOK_COLUMNS,[['n_amt (Dietary recall detail)','a','a','reID','voc']])
  self.csv('raw_data_Dietary_recall_detail.csv',('RowIndex',*k.IDENTIFIERS,'voc'),[['1',*self.rows[0]]])
  with self.assertRaisesRegex(ValueError,'requires one uniqID'):k.person_raw_file(self.r,['voc'])
 def test_recovery_preserves_original_named_file(self):
  z=self.r/'synthetic.zip'
  with zipfile.ZipFile(z,'w') as f:
   for n in ['raw_codebook.csv',self.member]:f.write(self.r/n,n)
  report=recover.inspect_archive(z,['voc'],'knhanes')
  self.assertEqual(list(report['data']),[self.member])
  self.assertEqual(report['data'][self.member]['rows'],2)
 def test_partial_output_checker_reads_original_special_filename(self):
  (self.r/'fixture_run_20261022.log').write_text('R_EXIT_CODE=0\n',encoding='utf-8')
  command=[sys.executable,str(ROOT/'scripts/check_definition_output.py'),'--formal-dir',str(self.r),
           '--db','knhanes','--raw-vars','voc','--expected-files',self.member+',raw_codebook.csv']
  result=subprocess.run(command,capture_output=True,text=True,encoding='utf-8')
  self.assertEqual(result.returncode,0,result.stdout+result.stderr)
  report=json.loads(result.stdout)
  self.assertTrue(any(x['check']=='KNHANES personal source-file contract' and x['ok'] for x in report['checks']))
 def test_output_checker_rejects_repeated_personal_source(self):
  self.csv('raw_codebook.csv',k.CODEBOOK_COLUMNS,[['n_amt (Dietary recall detail)','a','a','reID','voc']])
  (self.r/self.member).unlink()
  self.csv('raw_data_Dietary_recall_detail.csv',('RowIndex',*k.IDENTIFIERS,'voc'),[['1',*self.rows[0]]])
  result=subprocess.run([sys.executable,str(ROOT/'scripts/check_definition_output.py'),'--formal-dir',str(self.r),
    '--db','knhanes','--raw-vars','voc'],capture_output=True,text=True,encoding='utf-8')
  self.assertEqual(result.returncode,1)
  self.assertIn('requires one uniqID',result.stdout)

if __name__=='__main__':
 unittest.main()
