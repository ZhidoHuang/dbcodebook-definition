import csv
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from nhanes_export_contract import validate_package, validate_medicine_package, build_medicine_download_action, medicine_source_columns
from prepare_source_selection import build_action, browser_code
from recover_dbcodebook_export import database_page_url
from check_definition_output import check_long_table, expected_raw_header, workbook_source_columns


class NhanesAdapterTests(unittest.TestCase):
    def test_food_records_keep_defaults_aliases_cycles_and_original_rows(self):
        from nhanes_export_contract import DOCUMENT_PERIODS
        from recover_dbcodebook_export import inspect_archive
        for source in ('DRXIFF', 'DR1IFF', 'DR2IFF'):
            day = source[2]
            code = 'DRXFDCD' if source == 'DRXIFF' else f'DR{day}IFDCD'
            self.write('raw_codebook.csv', [['Variable','File type','newname'],
                [f'{code} ({source})','reID','food_code'], [f'DR{day}IGRMS ({source})','reID','grams']])
            filename = f'raw_data_{source}.csv'
            for has_year in (True, False):
                header = ['RowIndex','DOC_FILE','SEQN'] + (['YEAR'] if has_year else [])
                header += ([] if source == 'DRXIFF' else [f'DR{day}ILINE']) + ['food_code','grams']
                rows = []
                for document, period in DOCUMENT_PERIODS[source].items():
                    for _ in range(2):
                        rows.append([str(len(rows)+1),document+'.xpt','100'] + ([period] if has_year else []) +
                                    ([] if source == 'DRXIFF' else ['1']) + ['12345678','12.5'])
                self.write(filename, [header, *rows])
                facts = validate_package(self.root,[filename],['food_code','grams'])['files'][filename]
                self.assertEqual(facts['rows'],len(rows))
                self.assertEqual(facts['person_periods'],len(rows)//2)
                self.assertEqual(facts['record_unit'],'person_food_records')
                archive = self.root / 'synthetic_food.zip'
                with zipfile.ZipFile(archive,'w') as package:
                    for name in ('raw_codebook.csv',filename): package.write(self.root/name,name)
                self.assertEqual(inspect_archive(archive,['food_code','grams'],'nhanes')['data'][filename]['rows'],len(rows))
                rows[0][1] = 'DR1IFF_UNKNOWN'
                self.write(filename,[header,*rows])
                with self.assertRaises(ValueError): validate_package(self.root,[filename],['food_code','grams'])

    def test_food_selection_admits_registered_families(self):
        for source in ('DRXIFF','DR1IFF','DR2IFF'):
            action = build_action(f'DR{source[2]}IGRMS ({source})=grams','http://localhost:8000/home/')
            action['database'] = 'nhanes'
            self.assertIn('data-source-type',browser_code(action,'select'))
        for source in ('FPED_DR1IFF','FPED_DR2IFF','MPED_FOOD','CNPP_FRUIT','CNPP_ADDENDUM'):
            action = build_action(f'X ({source})=x','http://localhost:8000/home/')
            action['database'] = 'nhanes'
            self.assertIn('data-source-type',browser_code(action,'select'))
        for source in ('FNDDS_AddFoodDesc','TSF_Moding','FPED_DR3IFF','DRXFCD'):
            action = build_action(f'X ({source})=x','http://localhost:8000/home/')
            action['database'] = 'nhanes'
            with self.assertRaises(ValueError): browser_code(action,'select')

    def test_food_recipe_tables(self):
        from nhanes_export_contract import RECIPE_TABLES
        from prepare_source_selection import parse_selection
        self.assertEqual(set(RECIPE_TABLES), {'TSF_Rechead','TSF_Recing','FNDDS_MainFoodDesc',
            'FNDDS_SRLinks','FNDDS_MoistNFatAdjust','FNDDS_FNDDSIngred','FNDDS_MoistAdjust'})
        for wrong in ('Space Here (DR1IFF)=x', 'Gram Weight (TSF_Moding)=x', 'Bad Name (FNDDS_SRLinks)=x'):
            with self.assertRaises(ValueError):
                parse_selection(wrong)
        for source,(keys,foreign,docs) in RECIPE_TABLES.items():
            filename=f'raw_data_{source}.csv'
            identity=f'{keys[0]} ({source})'
            action=build_action(identity+'=food','http://localhost:8000/home/')
            action['database']='nhanes'
            self.assertIn('data-source-type',browser_code(action,'select'))
            book=[['Variable','File type','newname'],[identity,'noID','food']]
            self.write('raw_codebook.csv',book)
            header=['RowIndex','DOC_FILE','SOURCE_VERSION','food',*keys[1:],*foreign]
            dates={'Start Date':'1/01/1994','End Date':'11/30/1998'}
            data=[]
            for version,doc in docs.items():
                row=[len(data)+1,doc,version,'11111000',*[dates.get(k,1) for k in keys[1:]+foreign]]
                data.append(row)
                if 'Seq_num' in keys or 'Ingredient Sequence Number' in keys:
                    second=row.copy()
                    second[0]+=1
                    second[2+len(keys)]=2
                    data.append(second)
            self.write(filename,[header,*data])
            facts=validate_package(self.root,[filename],['food'])['files'][filename]
            self.assertEqual(facts['keys'],['SOURCE_VERSION','food',*keys[1:]])
            self.assertEqual(set(facts['keys_by_version']),set(docs))
            self.assertEqual(facts['rows'],len(data))
            bad=[[1,'other',*data[0][2:]], [1,data[0][1],'1900-1901',*data[0][3:]],
                 [1,*data[0][1:3],'invalid',*data[0][4:]]]
            if 'Start Date' in keys:
                bad.append([*data[0][:4],'02/30/1998',*data[0][5:]])
            if 'End Date' in keys:
                bad.append([*data[0][:5],'01/01/1993',*data[0][6:]])
            for row in bad:
                self.write(filename,[header,row])
                with self.assertRaises(ValueError):
                    validate_package(self.root,[filename],['food'])
            dup=[2,*data[0][1:3],'11111000.0',*data[0][4:]]
            if 'Start Date' in keys:
                dup[4]='01/01/1994'
            if foreign:
                dup[-1]='99'
            self.write(filename,[header,data[0],dup])
            with self.assertRaises(ValueError):
                validate_package(self.root,[filename],['food'])
        self.write('raw_codebook.csv',[['Variable','File type','newname'],
            ['Gram Weight (TSF_Recing)','noID','wt']])
        self.write('raw_data_TSF_Recing.csv',[
            ['RowIndex','DOC_FILE','SOURCE_VERSION','Survey Code','Start Date','End Date','Ingredient Sequence Number','wt'],
            [1,'Recing','1994-1998','11111000','01/01/1994','11/30/1998',1,73.5]])
        validate_package(self.root,['raw_data_TSF_Recing.csv'],['wt'])

    def test_food_references_have_version_specific_keys(self):
        from nhanes_export_contract import REFERENCE_RELEASES
        for source, docs in REFERENCE_RELEASES.items():
            filename = f'raw_data_{source}.csv'
            book = [['Variable','File type','newname'], [f'FOODCODE ({source})','noID','code']]
            self.write('raw_codebook.csv',book)
            header = ['RowIndex','DOC_FILE','SOURCE_VERSION','code','MODCODE']
            for doc, version in docs.items():
                single = source == 'CNPP_FRUIT' and version != '2003-2004'
                row = [1,doc,version,'11111000','' if single else '0.0']
                other = [2,doc,version,'11111001' if single else '11111000','' if single else '123']
                self.write(filename,[header,row,other])
                facts = validate_package(self.root,[filename],['code'])['files'][filename]
                self.assertEqual(facts['keys_by_version'][version],['code'] if single else ['code','MODCODE'])
                for bad in ([2,doc,version,'11111000.0','' if single else '0'],
                            [2,doc,version,'11111001','0' if single else ''],
                            [2,doc,'wrong','11111001',other[-1]], [3,*other[1:]]):
                    self.write(filename,[header,row,bad])
                    with self.assertRaises(ValueError):
                        validate_package(self.root,[filename],['code'])
            book[1][1] = 'reID'
            self.write('raw_codebook.csv',book)
            self.write(filename,[header,row])
            with self.assertRaises(ValueError):
                validate_package(self.root,[filename],['code'])

    def test_fped_detail_checks_day_person_period_and_line(self):
        from nhanes_export_contract import FPED_RELEASES
        for day in '12':
            source = f'FPED_DR{day}IFF'
            filename = f'raw_data_{source}.csv'
            self.write('raw_codebook.csv',[['Variable','File type','newname'],
                [f'DR{day}ILINE ({source})','reID','line'],[f'DR{day}I_ADD_SUGARS ({source})','reID','sugars']])
            header = ['RowIndex','DOC_FILE','SOURCE_VERSION','YEAR','SEQN','line',f'DR{day}IFDCD',f'DR{day}MC','sugars']
            rows = [[i,doc,m['source_version'],m['year'],'100','1','11111000','',0]
                    for i,(doc,m) in enumerate(FPED_RELEASES[source].items(),1)]
            rows.append([len(rows)+1,*rows[-1][1:5],2,*rows[-1][6:]])
            self.write(filename,[header,*rows])
            facts = validate_package(self.root,[filename],['line','sugars'])['files'][filename]
            self.assertEqual((facts['person_periods'],facts['repeated_rows']),(9,1))
            for index, value in [(1,'bad'),(2,'2017-2020'),(3,'2001-2002'),(4,''),(5,'1.0'),(6,''),(7,'bad')]:
                bad = rows[-1].copy()
                bad[index] = value
                self.write(filename,[header,*rows[:-1],bad])
                with self.assertRaises(ValueError):
                    validate_package(self.root,[filename],['line','sugars'])

    def test_medicine_export_preserves_seqn_only_contract(self):
        specs = [{'variable':'drug_I', 'list_id':'iVariables', 'selected_values':['CATEGORY']}]
        archive = self.root / 'medicine.zip'
        for rows, valid in [('1,1\n2,0\n', True), ('1,1\n1.0,0\n', False), ('1,2\n', False)]:
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('raw_drug.csv', 'SEQN,drug_I\n' + rows)
                package.writestr('raw_drug_detail.txt', '变量名: drug_I\n输入字段: CATEGORY\n')
            if valid:
                self.assertEqual(validate_medicine_package(archive, specs)['keys'], ['SEQN'])
                target = self.root / 'bookapp_medicine_download.zip'
                target.write_bytes(archive.read_bytes())
                with zipfile.ZipFile(target) as package:
                    for filename in ('raw_drug.csv','raw_drug_detail.txt'):
                        (self.root / filename).write_bytes(package.read(filename))
                record = {'medicine_export':{'variables':specs,'used_fields':['drug_I']}}
                self.assertEqual(medicine_source_columns(self.root, record), ['drug_I'])
                (self.root / 'raw_drug.csv').write_text('SEQN,drug_I\n1,0\n2,0\n')
                with self.assertRaises(ValueError):
                    medicine_source_columns(self.root, record)
            else:
                with self.assertRaises(ValueError):
                    validate_medicine_package(archive, specs)
        action = build_medicine_download_action('http://localhost:8000', 'one', self.root/'claim.json', specs)
        self.assertIn('downloadCapture', action['run_script'])
        self.assertIn('dbCodeBookMarkDownloadClickRequested();', action['run_script'])
        self.assertIn('Medicine selection differs', action['run_script'])

    def test_fped_full_registered_export_cycles(self):
        from nhanes_export_contract import FPED_RELEASES
        aliases = ['fruit1','fruit2']
        self.write('raw_codebook.csv', [['Variable','File type','newname'],
            ['DR1T_F_TOTAL (FPED_DR1TOT)','uniqID','fruit1'],
            ['DR2T_F_TOTAL (FPED_DR2TOT)','uniqID','fruit2']])
        files = []
        for day in (1,2):
            source = f'FPED_DR{day}TOT'
            name = f'raw_data_{source}.csv'
            files.append(name)
            self.write(name, [['RowIndex','DOC_FILE','SOURCE_VERSION','YEAR','SEQN',f'fruit{day}'],
                *[[str(i), doc, meta['source_version'], meta['year'], '1', 2]
                  for i,(doc,meta) in enumerate(FPED_RELEASES[source].items(),1)]])
        facts = validate_package(self.root, files, aliases)['files']
        self.assertEqual(facts[files[0]]['rows'],9)
        self.assertIn('2017-2020',facts[files[1]]['periods'])

    def test_fped_person_daily_source_contract(self):
        from recover_dbcodebook_export import inspect_archive
        self.write('raw_codebook.csv', [['Variable','File type','newname'],
            ['RIAGENDR','uniqID','sex'], ['DR1T_F_TOTAL (FPED_DR1TOT)','uniqID','fruit1'],
            ['DR2T_F_TOTAL (FPED_DR2TOT)','uniqID','fruit2']])
        self.write('raw_data.csv', [['SEQN','YEAR','sex'],['1','2015-2016','female']])
        files = ['raw_data.csv']
        for day in (1,2):
            name = f'raw_data_FPED_DR{day}TOT.csv'
            files.append(name)
            self.write(name, [['RowIndex','DOC_FILE','SOURCE_VERSION','YEAR','SEQN',f'fruit{day}'],
                ['1',f'fped_dr{day}tot_1516','2015-2016','2015-2016','1',2]])
        facts = validate_package(self.root, files, ['sex','fruit1','fruit2'])['files']
        self.assertEqual(facts[files[1]]['record_unit'], 'person_daily_total')
        self.assertEqual(facts[files[2]]['join_keys'], ['SEQN','YEAR'])
        archive = self.root / 'synthetic.zip'
        with zipfile.ZipFile(archive,'w') as package:
            for name in ['raw_codebook.csv', *files]:
                package.write(self.root/name,name)
        self.assertIn('data', inspect_archive(archive,['sex','fruit1','fruit2'],'nhanes'))
        for document, version, period, person, index in [
            ('fped_dr2tot_1516','2015-2016','2015-2016','1','1'),
            ('fped_dr1tot_1516','2017-2018','2015-2016','1','1'),
            ('fped_dr1tot_1516','2015-2016','2017-2018','1','1'),
            ('fped_dr1tot_1516','2015-2016','2015-2016','','1'),
            ('fped_dr1tot_1516','2015-2016','2015-2016','1','2')]:
            self.write(files[1], [['RowIndex','DOC_FILE','SOURCE_VERSION','YEAR','SEQN','fruit1'],
                [index,document,version,period,person,2]])
            with self.assertRaises(ValueError):
                validate_package(self.root, files, ['sex','fruit1','fruit2'])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.write('raw_codebook.csv', [['Variable', 'File type', 'newname'], ['RIAGENDR', 'uniqID', 'A_sex']])

    def write(self, name, rows):
        with (self.root / name).open('w', encoding='utf-8', newline='') as f:
            csv.writer(f).writerows(rows)

    def package(self, rows):
        self.write('raw_data.csv', [['SEQN', 'YEAR', 'A_sex'], *rows])
        return validate_package(self.root, ['raw_data.csv'], ['A_sex'])

    def test_distinct_overlapping_cycles_preserved(self):
        self.assertEqual(self.package([['1.0', '2017-2018', 'female'], ['1.0', '2017-2020', 'female']])['rows'], 2)

    def test_duplicate_numeric_equivalent_person_rejected(self):
        with self.assertRaises(ValueError):
            self.package([['1', '2017-2018', 'female'], ['1.0', '2017-2018', 'female']])

    def test_bad_period_and_missing_person_rejected(self):
        for row in [['1', '2018-2017', 'female'], ['', '2017-2018', 'female'], ['1', '2018', 'female']]:
            with self.assertRaises(ValueError):
                self.package([row])

    def test_repeated_source_not_accepted(self):
        self.write('raw_codebook.csv', [['Variable', 'File type', 'newname'], ['RIAGENDR', 'reID', 'A_sex']])
        with self.assertRaises(ValueError):
            self.package([['1', '2017-2018', 'female']])

    def test_explicit_source_type_required(self):
        action = build_action('RIAGENDR (常规(唯一SEQN))=A_sex', 'http://localhost:8000/home/')
        action['database'] = 'nhanes'
        self.assertIn('data-source-type', browser_code(action, 'select'))
        action = build_action('RIAGENDR (pooled)=A_sex', action['url'])
        action['database'] = 'nhanes'
        with self.assertRaises(ValueError):
            browser_code(action, 'select')

    def test_explicit_repeated_types_keep_person_rows(self):
        self.write('raw_codebook.csv', [['Variable', 'File type', 'newname'],
            ['RIAGENDR', 'uniqID', 'sex'], ['PADLEVEL (PAQIAF)', 'reID', 'level'],
            ['RXDUSE (RXQ_RX)', 'reID', 'use']])
        self.write('raw_data.csv', [['SEQN', 'YEAR', 'sex'], ['1', '2003-2004', 'female']])
        for name,column,value,document in [('PAQIAF','level','moderate','PAQIAF_C'),('RXQ_RX','use','yes','RXQ_RX_C')]:
            self.write('raw_data_'+name+'.csv', [['RowIndex','DOC_FILE','SEQN','YEAR',column],
                ['1',document,'1','2003-2004',value], ['2',document,'1','2003-2004',value]])
        data=validate_package(self.root,['raw_data.csv','raw_data_PAQIAF.csv','raw_data_RXQ_RX.csv'],['sex','level','use'])['files']
        self.assertEqual(data['raw_data_PAQIAF.csv']['rows'],2)
        self.assertEqual(data['raw_data_PAQIAF.csv']['person_periods'],1)
        self.assertEqual(data['raw_data_RXQ_RX.csv']['repeated_rows'],1)
        action=build_action('PADLEVEL (PAQIAF)=level\nRXDUSE (RXQ_RX)=use','http://localhost:8000/home/')
        action['database']='nhanes'
        self.assertIn('data-source-type',browser_code(action,'select'))

    def test_repeated_provenance_cannot_be_a_join_key_or_disappear(self):
        self.write('raw_codebook.csv',[['Variable','File type','newname'],['PADLEVEL (PAQIAF)','reID','level']])
        for row in [['1','','1','2003-2004','moderate'],['2','PAQIAF_C','1','2003-2004','moderate']]:
            self.write('raw_data_PAQIAF.csv',[['RowIndex','DOC_FILE','SEQN','YEAR','level'],row])
            with self.assertRaises(ValueError):
                validate_package(self.root,['raw_data_PAQIAF.csv'],['level'])

    def test_verified_document_cycle_without_year(self):
        self.write('raw_codebook.csv',[['Variable','File type','newname'],['PADLEVEL (PAQIAF)','reID','level']])
        self.write('raw_data_PAQIAF.csv',[['RowIndex','DOC_FILE','SEQN','level'],['1','PAQIAF.xpt','5.0','1.0'],['2','PAQIAF_B.xpt','5.0','1.0']])
        data=validate_package(self.root,['raw_data_PAQIAF.csv'],['level'])['files']['raw_data_PAQIAF.csv']
        self.assertEqual(data['person_periods'],2)
        self.assertEqual(data['document_periods'],{'PAQIAF.xpt':'1999-2000','PAQIAF_B.xpt':'2001-2002'})
        for header,row in [(['RowIndex','DOC_FILE','SEQN','level'],['1','PAQIAF_UNKNOWN.xpt','5','1']),(['RowIndex','DOC_FILE','SEQN','YEAR','level'],['1','PAQIAF.xpt','5','2001-2002','1'])]:
            self.write('raw_data_PAQIAF.csv',[header,row])
            with self.assertRaises(ValueError):validate_package(self.root,['raw_data_PAQIAF.csv'],['level'])

    def test_home_route(self):
        self.assertEqual(database_page_url("http://localhost:8000", "nhanes"), "http://localhost:8000/home/")

    def test_repeated_source_summary_preserves_explicit_lineage(self):
        self.write('raw_codebook.csv', [['Variable', 'File type', 'newname'],
            ['AGE', 'uniqID', 'age'], ['LEVEL (PAQIAF)', 'reID', 'level'],
            ['MINUTES (PAQIAF)', 'reID', 'minutes']])
        raw = ['age', 'level', 'minutes']
        summaries = [{'variable': 'moderate', 'source_variables': ['level', 'minutes'], 'method': '按人期及强度求和'},
                     {'variable': 'vigorous', 'source_variables': ['level', 'minutes'], 'method': '按人期及强度求和'}]
        columns, mapping = workbook_source_columns(self.root, raw, ['total'], summaries)
        self.assertEqual(columns, ['age', 'moderate', 'vigorous'])
        self.assertEqual(mapping['moderate'], ['level', 'minutes'])
        self.assertEqual(workbook_source_columns(self.root, raw, ['total'], None), (raw, {}))
        for invalid in [dict(summaries[0], source_variables=['age']),
                        dict(summaries[0], source_variables=['absent']),
                        dict(summaries[0], variable='total'), dict(summaries[0], method='')]:
            with self.assertRaises(ValueError):
                workbook_source_columns(self.root, raw, ['total'], [invalid])

    def test_numeric_or_character_seqn_preserves_raw_identity(self):
        from check_definition_output import check_identity_values
        with tempfile.TemporaryDirectory() as temp:
            raw = Path(temp) / "raw_data.csv"
            header = ["SEQN", "YEAR", "age"]
            with raw.open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream).writerows([header, ["123", "2017-2018", "44"], ["001", "2017-2018", "20"], ["41475.0", "2017-2018", "30"]])
            for seqn, year, expected in [
                (123, "2017-2018", True), (123.0, "2017-2018", True),
                (41475, "2017-2018", True), ("41475.000", "2017-2018", True),
                ("123", "2017-2018", True), (124, "2017-2018", False),
                (123, "2017-2020", False), (123.5, "2017-2018", False),
                (None, "2017-2018", False), (1, "2017-2018", False),
                ("001", "2017-2018", True), (123, 2017, False),
            ]:
                results = []
                check_identity_values(raw, header, [header, [seqn, year, 44]], header, results, "nhanes")
                self.assertEqual(all(item["ok"] for item in results), expected, (seqn, year, results))
            results = []
            check_identity_values(raw, header, [header, [123, "2017-2018", 44], [123, "2017-2018", 44]], header, results, "nhanes")
            self.assertFalse(all(item["ok"] for item in results), results)

    def test_long_table_keys(self):
        header = expected_raw_header('nhanes', ['A_sex'])
        self.assertEqual(header, ['SEQN', 'YEAR', 'A_sex'])
        self.assertTrue(check_long_table([header, ['1', '2017-2018', 'female']], header, [], 'nhanes'))
        self.assertFalse(check_long_table([header, ['1', '2017-2018', 'female'], ['1', '2017-2018', 'female']], header, [], 'nhanes'))


class NHANESIIIContractTests(unittest.TestCase):
    def test_default_period_projects_to_year_and_is_compared(self):
        from check_definition_output import check_identity_values
        with tempfile.TemporaryDirectory() as temp:
            raw = Path(temp) / 'raw_data_NHANES_III.csv'
            with raw.open('w', encoding='utf-8', newline='') as stream:
                csv.writer(stream).writerows([['SEQN','_survey_period','age'],['01.0','1988-1991','44']])
            for year, expected in [('1988-1991', True), ('1991-1994', False)]:
                results = []
                check_identity_values(raw, ['SEQN','_survey_period','age'],
                                      [['SEQN','YEAR','age'],['01.0',year,44]],
                                      ['SEQN','YEAR','age'], results, 'nhanesiii')
                self.assertEqual(all(item['ok'] for item in results), expected, results)

    def test_unique_person_export_and_rejection_boundaries(self):
        from nhanesiii_export_contract import validate_package as historical, RAW_NAME
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def write(name, rows):
                with (root/name).open('w', encoding='utf-8-sig', newline='') as stream:
                    csv.writer(stream).writerows(rows)
            dictionary = [['Survey', 'Variable', 'Label', 'File type', 'newname'],
                          ['NHANES III', 'AGE (Adult)', 'Age', 'uniqPersonID', 'age']]
            write('raw_codebook.csv', dictionary)
            write(RAW_NAME, [['SEQN', '_survey_period', 'age'], ['01.0', '1988-1994', '44']])
            before = (root/RAW_NAME).read_bytes()
            self.assertEqual(historical(root, [RAW_NAME], ['age'])['files'][RAW_NAME]['rows'], 1)
            self.assertEqual(before, (root/RAW_NAME).read_bytes())
            for rows in [[['SEQN','age'],['1','44'],['01.0','45']],
                         [['SEQN','age'],['','44']],
                         [['SEQN','age','unselected'],['1','44','x']],
                         [['SEQN','_survey_period','age'],['1','1963-1994','44']]]:
                write(RAW_NAME, rows)
                with self.assertRaises(ValueError): historical(root, [RAW_NAME], ['age'])
            write(RAW_NAME, [['SEQN','age'],['1','44']])
            for field, value in [(0,'NHANES I'),(3,'rePersonID')]:
                changed = [dictionary[0], dictionary[1].copy()]
                changed[1][field] = value
                write('raw_codebook.csv', changed)
                with self.assertRaises(ValueError): historical(root, [RAW_NAME], ['age'])
            write('raw_codebook.csv', dictionary)
            with self.assertRaises(ValueError): historical(root, [RAW_NAME,'raw_data_imputations.csv'], ['age'])
            self.assertTrue(check_long_table([['SEQN','YEAR','age'],['1','1988-1994',44]],
                                            ['SEQN','YEAR','age'],[], 'nhanesiii'))


if __name__ == '__main__':
    unittest.main()
