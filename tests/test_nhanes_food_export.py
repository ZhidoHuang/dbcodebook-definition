import csv
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from nhanes_food_export import expression_sources, validate_food_package
from check_definition_source_record import validate_download_package, primary_raw_name


class FoodExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.legacy = True
        self.text = None
        self.root = Path(self.temp.name)
        self.doc = {'name': 'milk', 'label': 'Milk', 'foods': {'2021-2023': ['11111000']}}
        self.fields = ['milk_d1', 'milk_g_d1', 'milk_d2', 'milk_g_d2']
        self.record = {'database': 'NHANES', 'food_export': {'schema_version': 1,
            'archive': 'bookapp_food_download.zip', 'used_fields': self.fields[:2]}}
        self.data = [['SEQN', 'YEAR', *self.fields], ['1', '2021-2023', '1', '120', '', '']]
        self.classes = [['definition', 'SOURCE_VERSION', 'YEAR', 'food_code', 'dataset'],
                        ['milk', '2021-2023', '2021-2023', '11111000', 'FNDDS']]

    def tearDown(self):
        self.temp.cleanup()

    def write(self):
        def csv_bytes(rows):
            text = io.StringIO(newline='')
            csv.writer(text).writerows(rows)
            return text.getvalue().encode('utf-8-sig')
        members = {'raw_food.csv': csv_bytes(self.data), 'food_classes.csv': csv_bytes(self.classes),
            'raw_food_codebook.csv': csv_bytes([['Variable','Label','Cycles','Notes'],
                *[[v,v,'2021-2023',''] for v in self.fields]]),
            'food_definitions.json': json.dumps(self.doc).encode()}
        if not self.legacy:
            members = {k: v for k, v in members.items() if k in {'raw_food.csv', 'food_definitions.json'}}
        if self.text is not None:
            members = {'raw_food.csv': members['raw_food.csv'], 'food_definitions.txt': self.text.encode('utf-8-sig')}
        with zipfile.ZipFile(self.root / 'bookapp_food_download.zip', 'w') as z:
            for name, content in members.items():
                z.writestr(name, content)
                (self.root / name).write_bytes(content)

    def check(self):
        self.write()
        return validate_food_package(self.root, self.record)

    def test_native_package_and_source_gate(self):
        self.assertEqual(self.check()['rows'], 1)
        self.assertEqual(validate_download_package(self.root, self.record)['used_fields'], self.fields[:2])
        self.assertEqual(primary_raw_name(self.record, 'NHANES'), 'raw_food.csv')

    def test_two_file_package_names_and_derived_dictionary(self):
        self.legacy = False
        self.doc['foods']['2021-2023'] = {'11111000': 'Milk, whole'}
        facts = self.check()
        self.assertEqual(facts['files'], ['food_definitions.json', 'raw_food.csv'])
        self.assertEqual([r['Variable'] for r in facts['codebook']], self.fields)
        self.assertEqual(facts['codebook'][0]['Label'], 'Milk（第1天，是否摄入）')
        self.assertEqual(validate_download_package(self.root, self.record)['rows'], 1)

    def test_named_foods_with_sparse_period_override(self):
        self.legacy = False
        self.doc['foods'] = {'2017-2018': {'11111000': 'Milk'}}
        self.doc['overrides'] = [{'version': '2017-2018', 'cycles': ['2017-2020']}]
        self.data[1][1] = '2017-2020'
        self.assertEqual(self.check()['field_periods']['milk_d1'], ['2017-2020'])
        self.doc['overrides'][0]['codes'] = ['99999999']
        with self.assertRaisesRegex(ValueError, 'unselected'):
            self.check()

    def test_readable_txt_package_and_period_mapping(self):
        self.text = '定义名称：Milk\n变量名：milk\n\n2017-2020（来源版本：2019-2020）\n11111000  Milk, whole\n'
        self.data[1][1] = '2017-2020'
        facts = self.check()
        self.assertEqual(facts['files'], ['food_definitions.txt', 'raw_food.csv'])
        self.assertEqual(facts['dictionary_file'], 'food_definitions.txt')
        self.assertEqual(facts['field_periods']['milk_d1'], ['2017-2020'])
        self.text += 'unknown line\n'
        with self.assertRaises(ValueError):
            self.check()

    def test_original_bytes_required(self):
        self.write()
        (self.root/'raw_food.csv').write_text('altered')
        with self.assertRaisesRegex(ValueError, 'changed after download'):
            validate_food_package(self.root,self.record)

    def test_duplicate_person_period(self):
        self.data.append(self.data[1])
        with self.assertRaisesRegex(ValueError,'Duplicate food person'): self.check()

    def test_invalid_value(self):
        for value in ['-1','NaN','inf','2']:
            with self.subTest(value=value):
                self.data[1][2]=value
                with self.assertRaisesRegex(ValueError,'Invalid food output'): self.check()

    def test_lineage_changed(self):
        self.classes[1][3]='11111001'
        with self.assertRaisesRegex(ValueError,'classes differ'): self.check()

    def test_unused_columns_preserved(self):
        self.assertEqual(len(self.check()['header']),6)
        self.record['food_export']['used_fields']=['unknown']
        with self.assertRaisesRegex(ValueError,'absent from export'): self.check()

    def test_wrong_database(self):
        self.record['database']='CHARLS'
        with self.assertRaisesRegex(ValueError,'requires NHANES'): self.check()

    def test_wrong_period(self):
        self.data[1][1]='2017-2018'
        with self.assertRaisesRegex(ValueError,'outside selected'): self.check()

    def test_legacy_envelope(self):
        self.doc={'format':'dbcodebook.nhanes.food-definitions','schema_version':1,
            'calculation_rule':'food-code-union-v1','definitions':[{'name':'milk','label':'Milk',
            'days':[1,2],'outputs':['flag','grams'],'selections':[{'dataset':'FNDDS',
            'version':'2021-2023','cycles':['2021-2023'],'food_codes':['11111000']}]}]}
        self.assertEqual(self.check()['food_period_rows'],1)
        self.doc['calculation_rule']='other'
        with self.assertRaisesRegex(ValueError,'Unsupported'): self.check()

    def test_combined_period_and_early_source(self):
        doc={'definitions':[{'name':'old','foods':{'1999-2000':['11111000']}},
                            {'name':'new','foods':{'2019-2020':['11111000']}}]}
        _, foods, periods=expression_sources(doc)
        self.assertEqual(foods[('old','1999-2000','1999-2000','11111000')],'NHANES')
        self.assertEqual(periods['new'],{'2017-2020'})

    def test_default_contract_unchanged(self):
        self.assertEqual(primary_raw_name({'database':'NHANES'},'NHANES'),'raw_data.csv')


if __name__=='__main__': unittest.main()
