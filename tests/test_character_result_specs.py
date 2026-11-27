"""Opaque character result contract: synthetic cells, no raw-data research."""
from copy import deepcopy
import csv
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from definition_display import result_specs,compare_result_values,confirmed_result_label
from check_reader_copy import check_tree_result_order,read_copy
from check_definition_output import _xlsx_row_values,read_table_rows,ET,NS_MAIN

class CharacterResults(unittest.TestCase):
 def setUp(self):
  self.names=['JC_balance_right_duration_raw','JC_balance_left_duration_raw']
  self.plan={'result_spec_version':1,'topic_kind':'module','approved_analysis_vars':self.names,
   'definition_plan':[{'analysis_var':name,'prefix':'JC_','value_type':'character','unit':'',
    'display_name':label} for name,label in zip(self.names,['右脚原记录','左脚原记录'])]}
 def test_character_requires_no_category_enumeration(self):
  specs,missing=result_specs(self.plan)
  self.assertEqual(list(specs),self.names);self.assertFalse(missing)
  self.assertTrue(all(x['value_type']=='character' and 'allowed_values' not in x for x in specs.values()))
  self.assertEqual(confirmed_result_label(specs[self.names[0]]),'右脚原记录')
 def test_character_is_not_category_enumeration(self):
  for allowed in [[],['0010'],[10]]:
   bad=deepcopy(self.plan);bad['definition_plan'][0]['allowed_values']=allowed
   with self.assertRaisesRegex(ValueError,'raw character records'):result_specs(bad)
 def test_exact_strings_and_NA_are_untouched(self):
  rows=[self.names,['0010','0007'],['0061','既定原文?'],[' 0010 ','x_y'],[None,None]]
  before=deepcopy(rows)
  for csv_input in [False,True]:
   report=compare_result_values(rows,self.plan,csv_input=csv_input)
   self.assertFalse(report['errors']);self.assertFalse(report['not_checked'])
   self.assertEqual(report['checked'][0]['nonmissing'],3)
  self.assertEqual(rows,before)
 def test_numeric_boolean_and_structured_cells_rejected(self):
  for value in [10,10.0,True,[],{},('0010',)]:
   for csv_input in [False,True]:
    with self.subTest(value=value,csv=csv_input):
     report=compare_result_values([self.names,[value,'0010']],self.plan,csv_input=csv_input)
     self.assertEqual(report['errors'][0]['variable'],self.names[0])
     self.assertEqual(report['errors'][0]['invalid_cells'],1)
 def test_missing_result_column_still_rejected(self):
  report=compare_result_values([[self.names[0]],['0010']],self.plan)
  self.assertEqual(report['errors'][0]['error'],'result column missing')
 def test_unknown_type_prefix_and_incomplete_result_still_rejected(self):
  for change in [('value_type','text'),('value_type','array'),('value_type','object'),('prefix','Lab_')]:
   bad=deepcopy(self.plan);bad['definition_plan'][0][change[0]]=change[1]
   with self.assertRaises(ValueError):result_specs(bad)
  bad=deepcopy(self.plan);bad['definition_plan'].pop()
  with self.assertRaisesRegex(ValueError,'missing definition_plan'):result_specs(bad)
 def test_numeric_and_categorical_semantics_unchanged(self):
  plan={'result_spec_version':1,'approved_analysis_vars':['Lab_x','Demo_sex'],
   'definition_plan':[{'analysis_var':'Lab_x','prefix':'Lab_','value_type':'numeric','unit':'g'},
    {'analysis_var':'Demo_sex','prefix':'Demo_','value_type':'categorical','allowed_values':['Male','Female']}]}
  self.assertFalse(compare_result_values([['Lab_x','Demo_sex'],[10,'Male']],plan)['errors'])
  for row in [['10','Male'],[True,'Male'],[10,1],[10,'Other']]:
   self.assertTrue(compare_result_values([['Lab_x','Demo_sex'],row],plan)['errors'])
  self.assertFalse(compare_result_values([['Lab_x','Demo_sex'],['1e1','Male']],plan,csv_input=True)['errors'])
  for index,key in [(0,'unit'),(1,'allowed_values')]:
   bad=deepcopy(plan);del bad['definition_plan'][index][key]
   with self.assertRaisesRegex(ValueError,'missing result facts'):result_specs(bad)
 def test_xlsx_string_cells_remain_strings(self):
  row=f'<row xmlns="{NS_MAIN[1:-1]}"><c r="A1" t="inlineStr"><is><t>0010</t></is></c><c r="B1" t="s"><v>0</v></c></row>'
  values=_xlsx_row_values(ET.fromstring(row),['0007'])
  self.assertEqual(values,['0010','0007'])
  self.assertFalse(compare_result_values([self.names,values],self.plan)['errors'])
  numeric=f'<row xmlns="{NS_MAIN[1:-1]}"><c r="A1"><v>10</v></c><c r="B1" t="inlineStr"><is><t>0007</t></is></c></row>'
  self.assertTrue(compare_result_values([self.names,_xlsx_row_values(ET.fromstring(numeric),[])],self.plan)['errors'])
 def test_csv_reader_never_infers_character_numbers(self):
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'synthetic.csv'
   with path.open('w',encoding='utf-8',newline='') as stream:csv.writer(stream).writerows([self.names,['0010','0007'],['0061','原文?'],['','']])
   before=path.read_bytes();rows=read_table_rows(path)
   self.assertEqual(rows,[self.names,['0010','0007'],['0061','原文?'],[None,None]])
   self.assertFalse(compare_result_values(rows,self.plan,csv_input=True)['errors'])
   self.assertEqual(path.read_bytes(),before)
 def test_tree_meta_and_identity_contract_unchanged(self):
  specs,_=result_specs(self.plan);labels={x['analysis_var']:x['display_name'] for x in specs.values()}
  for meta in ['原始字符记录','无单位']:
   tree='```tree\n原记录\n'+'\n'.join(f'- [[result:{n}|{labels[n]}]] [[meta:{meta}]] [[period:2016 年]]' for n in self.names)+'\n```'
   got=check_tree_result_order(tree,self.names,labels,require_explicit=True,result_spec=specs)
   self.assertEqual(got['variables'],self.names)
   with self.assertRaises(ValueError):check_tree_result_order(tree,self.names[::-1],labels,require_explicit=True,result_spec=specs)
  tree='```tree\n原记录\n'+'\n'.join(f'- [[result:{n}|{labels[n]}]] [[period:2016 年]]' for n in self.names)+'\n```'
  with self.assertRaisesRegex(ValueError,'缺少取值或单位'):check_tree_result_order(tree,self.names,labels,require_explicit=True,result_spec=specs)
 def test_copy_parser_keeps_character_records(self):
  tree='```tree\n原记录\n'+'\n'.join(f'- [[result:{x["analysis_var"]}|{x["display_name"]}]] [[meta:原始字符记录]]' for x in self.plan['definition_plan'])+'\n```'
  cards='\n\n'.join('### '+x['analysis_var']+'\n\n#### 定义\n\n'+x['display_name']+'\n\n#### 定义逻辑\n\n保留原始字符记录。\n\n#### 分类\n\n- 字符型原始记录。' for x in self.plan['definition_plan'])
  copy='---\ntopic_kind: module\n---\n\n## 摘要导读\n\n本主题定义 **2** 个变量：①右脚原记录、②左脚原记录。\n\n'+tree+'\n\n## Criteria\n\n'+cards+'\n\n## 小book提示\n\n本主题没有需要单独提示的主题级边界\n'
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'synthetic-copy.md';path.write_text(copy,encoding='utf-8')
   parsed=read_copy(path,self.names,self.plan,require_result_identity=True)
   self.assertFalse(parsed['result_facts_not_checked']);self.assertEqual(list(parsed['criteria']),self.names)

 def test_identity_and_long_row_guards_still_apply(self):
  from check_definition_output import check_identity_values,check_long_table
  header=['ID','Wave_id',self.names[0]]
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'synthetic_raw.csv'
   with path.open('w',encoding='utf-8',newline='') as stream:csv.writer(stream).writerows([header,['2016|001|01','2016','0010']])
   rows=[header,['2016|001|01','2016','0010']];checks=[]
   check_identity_values(path,header,rows,header,checks,'mhas')
   self.assertFalse(any(x.get('ok') is False for x in checks),checks)
   for values in [['2016|001|1','2016','0010'],['2016|001|01',2016,'0010']]:
    checks=[];check_identity_values(path,header,[header,values],header,checks,'mhas')
    self.assertTrue(any(x.get('ok') is False for x in checks),checks)
   checks=[]
   self.assertFalse(check_long_table(rows+[rows[1]],header,checks,'mhas'))

 def test_physical_excel_error_differs_from_literal_same_text(self):
  import zipfile
  from check_definition_output import read_xlsx_rows
  main=NS_MAIN[1:-1]
  workbook=f'<workbook xmlns="{main}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="data" sheetId="1" r:id="rId1"/></sheets></workbook>'
  rels='<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'
  header='<row r="1">'+''.join(f'<c r="{c}1" t="inlineStr"><is><t>{name}</t></is></c>' for c,name in zip('AB',self.names))+'</row>'
  def table(error):
   first='<c r="A2" t="e"><v>#VALUE!</v></c>' if error else '<c r="A2" t="inlineStr"><is><t>#VALUE!</t></is></c>'
   return f'<worksheet xmlns="{main}"><sheetData>{header}<row r="2">{first}<c r="B2" t="inlineStr"><is><t>0007</t></is></c></row></sheetData></worksheet>'
  with tempfile.TemporaryDirectory() as temp:
   loaded={}
   for error in [True,False]:
    path=Path(temp)/('error.xlsx' if error else 'literal.xlsx')
    with zipfile.ZipFile(path,'w') as archive:
     archive.writestr('xl/workbook.xml',workbook);archive.writestr('xl/_rels/workbook.xml.rels',rels);archive.writestr('xl/worksheets/sheet1.xml',table(error))
    before=path.read_bytes();loaded[error]=read_xlsx_rows(path);self.assertEqual(path.read_bytes(),before)
   error,literal=loaded[True][1][0],loaded[False][1][0]
   self.assertEqual(error,literal);self.assertEqual(str(error),'#VALUE!')
   self.assertEqual(getattr(error,'xlsx_cell_type',None),'e')
   self.assertIs(type(literal),str)
   self.assertTrue(compare_result_values(loaded[True],self.plan)['errors'])
   self.assertFalse(compare_result_values(loaded[False],self.plan)['errors'])
   self.assertEqual(loaded[False][1][1],'0007')
   # Both legacy branches retain their existing treatment of the same values.
   for kind,allowed in [('numeric',None),('categorical',['#VALUE!'])]:
    spec={'analysis_var':'JC_x','prefix':'JC_','value_type':kind,'unit':''}
    if allowed is not None:spec['allowed_values']=allowed
    plan={'result_spec_version':1,'approved_analysis_vars':['JC_x'],'definition_plan':[spec]}
    a=compare_result_values([['JC_x'],[error]],plan)
    b=compare_result_values([['JC_x'],[literal]],plan)
    self.assertEqual(bool(a['errors']),bool(b['errors']))
    self.assertEqual(bool(a['errors']),kind=='numeric')

if __name__=='__main__':unittest.main()
