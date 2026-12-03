import sys,pathlib,json,csv,tempfile,unittest,copy
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
from stable_source_binding import validate_bindings,validate_analysis
from check_definition_source_record import validate_questionnaire_path_closure,validate_render_identity_contract
class StableBindingTests(unittest.TestCase):
 def write(self,p,name,rows,header=None):
  with (p/name).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=header or list(rows[0]));w.writeheader();w.writerows(rows)
 def fixture(self,p,db):
  if db=='HRS':
   from hrs_export_contract import cross_wave_member
   pf='ADVERSITY_AND_TRAUMA_CROSS_WAVE_LIFECOURSE_EXPERIENCES_OF_ADVERSITY_AND_TRAUMA_AGGREGATED_DATA_RESPONDENT';sf='CHILDHOOD_HEALTH_AND_FAMILY_CHILDHOOD_FAMILY_AND_HEALTH_RESPONDENT'
   main,source=cross_wave_member(pf),cross_wave_member(sf);target='2006-2019';sp='2016';keys=['HHID','PN'];identity=f'X ({sf})';period='year'
   book=[{'Variable':f'T ({pf})','newname':'T','File type':'uniqPersonID','Label':'trauma'},{'Variable':identity,'newname':'X','File type':'uniqPersonID','Label':'history'}]
   self.write(p,main,[dict(ID='A',HHID='000001',PN='001',Wave_id=target,T='0'),dict(ID='B',HHID='000002',PN='001',Wave_id=target,T='1')])
   self.write(p,source,[dict(ID='A',HHID='000001',PN='001',Wave_id=sp,X='YES'),dict(ID='C',HHID='000003',PN='001',Wave_id=sp,X='NO')]);people=[('000001','001'),('000002','001')]
  elif db=='SHARE':
   main=source='raw_data.csv';target='Wave 3';sp='Wave 6';keys=['mergeid'];identity='dn127_1 (DN)';period='Wave_id';people=[('A',),('B',)]
   book=[{'Variable':identity,'newname':'X','File type':'uniqID','Label':'history','Period':sp,'Match key':'Wave_id + mergeid（ID）'}]
   self.write(p,main,[dict(ID='Wave 3_A',Wave_id=target,mergeid='A',X=''),dict(ID='Wave 3_B',Wave_id=target,mergeid='B',X=''),dict(ID='Wave 6_A',Wave_id=sp,mergeid='A',X='1990'),dict(ID='Wave 6_C',Wave_id=sp,mergeid='C',X='2000')])
  else:
   main=source='raw_data.csv';target='Wave 3';sp='Wave 1';keys=['idauniq'];identity='X (Core data)';period='Wave_id';people=[('001',),('002',)]
   book=[{'Variable':identity,'newname':'X','File type':'uniqID','Label':'history'}]
   self.write(p,main,[dict(ID='Wave 3_001',idauniq='001',Wave_id=target,X=''),dict(ID='Wave 3_002',idauniq='002',Wave_id=target,X=''),dict(ID='Wave 1_001',idauniq='001',Wave_id=sp,X='1990'),dict(ID='Wave 1_003',idauniq='003',Wave_id=sp,X='2000')])
  self.write(p,'raw_codebook.csv',book)
  b=dict(analysis_var='Index_test',target_period=target,primary_file=main,primary_period=target,source_group='history',source_file=source,source_identities=[identity],source_periods=[sp],join_keys=keys,join_type='left',evidence='Explicit childhood stable history',source_columns=[dict(alias='X',source_period=sp,analysis_column='bound_X')])
  r=dict(database=db,source_groups=[dict(concept='history',periods=[sp],source_identities=[identity],raw_variables=['X'])],definition_plan=[dict(analysis_var='Index_test',periods=[target],source_groups=['history'])],approved_analysis_vars=['Index_test'],analysis_source_bindings=[b])
  audit=[dict(zip(keys,k),**{period:target,'bound_X':('YES' if db=='HRS' else '1990') if i==0 else ''}) for i,k in enumerate(people)]
  self.write(p,'analysis_source_values.csv',audit);header=keys+[period,'Index_test'];rows=[header]+[list(k)+[target,1 if i==0 else None] for i,k in enumerate(people)]
  if db=='ELSA':
   header.insert(0,'ID');rows=[header]+[[target+'_'+k[0],*row] for k,row in zip(people,rows[1:])]
  return r,rows,header,audit
 def test_real_transport_contracts_and_values(self):
  for db in ['HRS','SHARE','ELSA']:
   with self.subTest(db=db),tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d);r,rows,header,audit=self.fixture(p,db);fact=validate_analysis(p,rows,header,r);self.assertTrue(fact['source_values_checked']);self.assertEqual(fact['bindings'][0]['unmatched_people'],1)
    audit[1]['bound_X']='0';self.write(p,'analysis_source_values.csv',audit)
    with self.assertRaisesRegex(ValueError,'unmatched NA'):validate_analysis(p,rows,header,r)
 def test_frame_expansion_and_auxiliary_only(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,rows,header,audit=self.fixture(p,'SHARE');rows.append(['C','Wave 3',0]);audit.append(dict(mergeid='C',Wave_id='Wave 3',bound_X='2000'));self.write(p,'analysis_source_values.csv',audit)
   with self.assertRaisesRegex(ValueError,'introduced primary'):validate_analysis(p,rows,header,r)
 def test_wrong_period_identity_and_missing_coverage(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,rows,h,a=self.fixture(p,'HRS')
   for field,val in [('source_periods',['2007']),('source_identities',['X (fake)'])]:
    v=copy.deepcopy(r);v['analysis_source_bindings'][0][field]=val
    with self.assertRaises(ValueError):validate_bindings(v)
   r.update(exploration_log=[{'step':1,'action':'official_material_review'}],questionnaire_coverage=[dict(source_group='history',period='2016',status='questionnaire')],questionnaire_path_closure=[])
   with self.assertRaisesRegex(ValueError,'missing='):validate_questionnaire_path_closure(r,r['exploration_log'],r['source_groups'],r['approved_analysis_vars'],r['definition_plan'],require_observed=False)
 def test_planned_binding_success_and_missing_declaration(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,*_=self.fixture(p,'HRS');target=r['definition_plan'][0]['periods'][0]
   r.update(exploration_log=[{'step':1,'action':'official_material_review'}],questionnaire_coverage=[dict(source_group='history',period='2016',status='questionnaire')])
   branch=dict(path_id='VALID',entry_condition='Original answer available',route=['Original source binding'],terminal_outcome='Known result',definition_result='1',required_raw_variables=['X'],observed_count=None,unexplained_count=None)
   r['questionnaire_path_closure']=[dict(analysis_var='Index_test',period=target,source_groups=['history'],branches=[branch],all_observed_paths_mapped=None,structural_missing_explained=None,evidence_steps=[1])]
   self.assertEqual(validate_questionnaire_path_closure(r,r['exploration_log'],r['source_groups'],r['approved_analysis_vars'],r['definition_plan'],require_observed=False)['branches'],1)
   v=copy.deepcopy(r);v.pop('analysis_source_bindings')
   with self.assertRaisesRegex(ValueError,'outside its sources'):validate_questionnaire_path_closure(v,v['exploration_log'],v['source_groups'],v['approved_analysis_vars'],v['definition_plan'],require_observed=False)
   def literal(v):
    if isinstance(v,dict):return 'list('+','.join(k+'='+literal(x) for k,x in v.items())+')'
    if isinstance(v,list):return 'list('+','.join(literal(x) for x in v)+')'
    return json.dumps(v)
   validate_render_identity_contract('render_definition_bundle(analysis_source_bindings='+literal(r['analysis_source_bindings'])+')',r,'HRS')

 def test_original_period_and_duplicate_source_rows_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,rows,h,a=self.fixture(p,'SHARE')
   with (p/'raw_data.csv').open(encoding='utf8',newline='') as f:raw=list(csv.DictReader(f))
   raw[0]['X']='1990';self.write(p,'raw_data.csv',raw)
   with self.assertRaisesRegex(ValueError,'outside original source periods'):validate_analysis(p,rows,h,r)

 def test_output_gate_calls_source_value_check(self):
  from check_definition_output import check_identity_values
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,rows,h,a=self.fixture(p,'SHARE');a[1]['bound_X']='0';self.write(p,'analysis_source_values.csv',a)
   results=[];check_identity_values(p/'raw_data.csv',['ID','Wave_id','mergeid','X'],rows,h,results,'share',source_record=r)
   self.assertTrue(any(x.get('status')=='FAIL' or x.get('ok') is False for x in results),results)

 def test_renderer_missing_literal_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,*_=self.fixture(p,'HRS')
   with self.assertRaisesRegex(ValueError,'stable source bindings'):validate_render_identity_contract('render_definition_bundle(data=x)',r,'HRS')
 def test_elsa_join_key_original_id_and_primary_frame(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,rows,h,a=self.fixture(p,'ELSA')
   bad=copy.deepcopy(r);bad['analysis_source_bindings'][0]['join_keys']=['ID']
   with self.assertRaisesRegex(ValueError,'original person keys'):validate_bindings(bad)
   badrows=copy.deepcopy(rows);badrows[1][0]='Wave 3_changed'
   with self.assertRaisesRegex(ValueError,'original primary row'):validate_analysis(p,badrows,h,r)
   for change in ['add','remove']:
    ar=copy.deepcopy(rows);audit=copy.deepcopy(a)
    if change=='add':ar.append(['Wave 3_003','003','Wave 3',None]);audit.append(dict(idauniq='003',Wave_id='Wave 3',bound_X='2000'))
    else:ar.pop();audit.pop()
    self.write(p,'analysis_source_values.csv',audit)
    with self.assertRaisesRegex(ValueError,'introduced primary'):validate_analysis(p,ar,h,r)
 def test_elsa_numeric_workbook_identity_through_output_gate(self):
  import html,zipfile
  from check_definition_output import read_xlsx_rows,check_identity_values
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d);r,rows,h,a=self.fixture(p,'ELSA')
   with (p/'raw_data.csv').open(encoding='utf8',newline='') as f:raw=list(csv.DictReader(f))
   for row in raw:
    row['idauniq']=str(100000+int(row['idauniq']));row['ID']=row['Wave_id']+'_'+row['idauniq']
   self.write(p,'raw_data.csv',raw)
   for row in a:row['idauniq']=str(100000+int(row['idauniq']))
   for row in rows[1:]:row[1]=100000+int(row[1]);row[0]=row[2]+'_'+str(row[1])
   def gate(candidate,audit):
    self.write(p,'analysis_source_values.csv',audit)
    with zipfile.ZipFile(p/'analysis.xlsx','w') as z:
     z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="data" sheetId="1" r:id="rId1"/></sheets></workbook>')
     z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
     body=[]
     for i,row in enumerate(candidate,1):
      cells=[]
      for j,value in enumerate(row):
       cell=f'{chr(65+j)}{i}'
       if isinstance(value,int):cells.append(f'<c r="{cell}" t="n"><v>{value}</v></c>')
       elif value is not None:cells.append(f'<c r="{cell}" t="inlineStr"><is><t>{html.escape(str(value))}</t></is></c>')
      body.append(f'<row r="{i}">'+''.join(cells)+'</row>')
     z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+''.join(body)+'</sheetData></worksheet>')
    loaded=read_xlsx_rows(p/'analysis.xlsx')
    self.assertIsInstance(loaded[1][1],int)
    results=[];check_identity_values(p/'raw_data.csv',list(raw[0]),loaded,loaded[0],results,'elsa',source_record=r)
    return results
   good=gate(rows,a)
   self.assertTrue(all(x['ok'] for x in good),good)
   for fault in ['ID','value','person','add','remove']:
    with self.subTest(fault=fault):
     changed=copy.deepcopy(rows);audit=copy.deepcopy(a)
     if fault=='ID':changed[1][0]='Wave 3_changed'
     elif fault=='value':audit[0]['bound_X']='2000'
     elif fault=='person':changed[1][1]=100003;audit[0]['idauniq']='100003'
     elif fault=='add':changed.append(['Wave 3_100003',100003,'Wave 3',None]);audit.append(dict(idauniq='100003',Wave_id='Wave 3',bound_X='2000'))
     else:changed.pop();audit.pop()
     result=gate(changed,audit)
     self.assertTrue(any(not x['ok'] for x in result),result)
   # A numeric cell must not silently erase leading zeroes in an original key.
   r,rows,h,a=self.fixture(p,'ELSA')
   for row in rows[1:]:row[1]=int(row[1])
   self.assertTrue(any(not x['ok'] for x in gate(rows,a)))
if __name__=='__main__':unittest.main()
