import base64
from pathlib import Path
import tempfile
import unittest

from scripts.common import Plan, flag, legacy, number, read_snapshot
from scripts.import_pav96 import CATALOG_FIELDS, EVIDENCE_FIELDS, build_catalog
from scripts.migrate_sqlite import LegacyData, TABLES, build_legacy


def baseline():
    tables = {t: [] for t in TABLES}
    tables.update(
        sources=[dict(id=3, identifier='10.1000/test', kind='publication', parent_source_id=None)],
        raw_records=[dict(id=1, source_id=3, file_name='original.csv', line_number=2,
                          status='accepted', fields_json='{"cas":"123-45-6"}')],
        compounds=[dict(id=1, name='test', raw_record_id=1, canonical_smiles='CC', fingerprint=b'\x00\xff')],
        samples=[dict(id=7, name='mixture', kind='mixture', raw_record_id=1)],
        properties=[dict(id=1, code='cmc', name='CMC', preferred_unit='mol/L')],
        conditions=[dict(id=9, temperature_c=25., medium='water')],
        measurements=[dict(id=100, sample_id=7, property_id=1, condition_id=9,
                           source_id=3, raw_record_id=1, normalized_value=.001,
                           normalized_unit='mol/L', normalization_status='reported_unit', is_calculated=0)],
        sample_components=[dict(sample_id=7, compound_id=1, fraction=.5, fraction_kind='mass')],
        measurement_values=[dict(measurement_id=100, position=1, value=1., raw_value='1', raw_unit='mmol/L')],
        measurement_provenance=[dict(raw_record_id=1, measurement_id=100, sample_id=7)],
        sample_enrichment=[dict(sample_id=7, raw_record_id=1)],
        hld_parameters=[dict(raw_record_id=1, sample_id=7, k=.17, b='I')],
        routes=[dict(id=1, compound_id=1, source_id=3, description='as reported')],
    )
    return LegacyData(build_legacy(tables), tables, 'fixture-hash')


def row(**overrides):
    result = dict.fromkeys(CATALOG_FIELDS + EVIDENCE_FIELDS, '')
    result.update(catalog_row='2', name='Catalogue mixture', reference_smiles='CC',
                  reference_match_type='representative_or_analogue',
                  record_kind='measurement', measurement_id='100', sample_id='7',
                  sample_name='mixture', match_type='analogue', property_code='cmc',
                  value='0,001', unit='mol/L', normalization_status='reported_unit',
                  is_calculated='0', source_identifier='https://doi.org/10.1000/TEST',
                  source_locator='p. 10', medium='water', temperature_c='25')
    result.update(overrides)
    return result


class ImportTests(unittest.TestCase):
    def test_routes_keep_catalog_and_source_even_without_exact_product(self):
        data = baseline()
        route = data.tables['routes'][0]
        route.update(route_id='r1', catalog_row=2, raw_record_id=1,
                     compound_match_status='representative_only', compound_id=None)
        data.plan = build_legacy(data.tables)
        catalog, _ = build_catalog([row()], data)
        self.assertEqual(len(catalog.edges['CatalogEntry', 'HAS_ROUTE', 'Route']), 1)
        self.assertEqual(len(data.plan.edges['Route', 'FROM_RECORD', 'RawRecord']), 1)
        self.assertEqual(len(data.plan.edges['Route', 'REPORTED_IN', 'Source']), 1)
        self.assertFalse(data.plan.edges['Route', 'PRODUCES', 'Compound'])
        with self.assertRaisesRegex(ValueError, 'Missing endpoint'):
            build_catalog([row(catalog_row='3')], data)
        route['compound_id'] = 1
        with self.assertRaisesRegex(ValueError, 'Unverified product'):
            build_legacy(data.tables)
        route.update(compound_match_status='exact_inchi_key', product_inchi_key_full='A')
        data.tables['compounds'][0]['inchi_key_full'] = 'B'
        with self.assertRaisesRegex(ValueError, 'Unverified product'):
            build_legacy(data.tables)
        route['product_inchi_key_full'] = 'B'
        self.assertEqual(len(build_legacy(data.tables).edges['Route', 'PRODUCES', 'Compound']), 1)

    def test_numeric_and_boolean_validation(self):
        self.assertEqual(number('1,25e-3'), .00125)
        self.assertIsNone(number(''))
        self.assertIsNone(flag(''))
        self.assertIs(flag('0'), False)
        for value in ('NaN', 'inf', '10-20'):
            with self.assertRaises(ValueError):
                number(value)
        with self.assertRaises(ValueError):
            flag('yes')

    def test_legacy_provenance_enrichment_and_fingerprint(self):
        p = baseline().plan
        self.assertEqual(p.nodes['Sample'][legacy('Sample', 7)]['enriched_cas'], '123-45-6')
        self.assertEqual(base64.b64decode(p.nodes['Compound'][legacy('Compound', 1)]['fingerprint_base64']), b'\x00\xff')
        self.assertEqual(len(p.edges['RawRecord', 'SUPPORTS', 'Measurement']), 1)
        self.assertEqual(len(p.edges['Sample', 'HAS_REFERENCED_MEASUREMENT', 'Measurement']), 1)
        self.assertEqual(len(p.edges['Route', 'PRODUCES', 'Compound']), 1)
        self.assertEqual(next(iter(p.edges['Sample', 'HAS_COMPONENT', 'Compound'].values()))['props']['fraction'], .5)

    def test_reuse_one_measurement_for_multiple_catalogue_entries(self):
        p, stats = build_catalog([row(), row(catalog_row='3', name='Other catalogue entry')], baseline())
        self.assertEqual(stats['reused_legacy_measurements'], 1)
        self.assertEqual(len(p.nodes['Measurement']), 0)
        self.assertEqual(len(p.edges['CatalogEntry', 'HAS_EVIDENCE', 'Measurement']), 2)
        self.assertEqual(len(p.nodes['Compound']), 0)

    def test_existing_id_conflict_rejected_before_writes(self):
        for change in (dict(value='0,002'), dict(sample_id='8'), dict(unit='mM'),
                       dict(temperature_c='30'), dict(source_identifier='10.1000/other')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'conflicts with SQLite'):
                build_catalog([row(**change)], baseline())

    def test_summary_parameter_and_lab_are_distinct(self):
        rows = [row(record_kind='source_summary', summary_statistic='median', summary_n='2'),
                row(record_kind='source_parameter', hld_k='0,17', hld_at='0,01', hld_b='I'),
                row(record_kind='reported_lab_value', is_calculated='', formulation_dose_percent='0,5')]
        p, _ = build_catalog(rows, baseline())
        self.assertEqual(len(p.nodes['Summary']), 1)
        params = next(iter(p.nodes['ParameterSet'].values()))
        self.assertEqual((params['hld_k'], params['hld_at'], params['hld_b']), (.17, .01, 'I'))
        lab = next(iter(p.nodes['Measurement'].values()))
        self.assertEqual(lab['record_kind'], 'reported_lab_value')
        self.assertEqual(lab['formulation_dose_percent'], .5)
        self.assertNotIn('is_calculated', lab)

    def test_missing_normalized_value_and_units_remain_missing(self):
        p, _ = build_catalog([row(measurement_id='new-id', sample_id='new-sample',
            value='', unit='', normalization_status='unit_not_comparable',
            reported_value_1='0.5', reported_unit_1='wt%')], baseline())
        m = p.nodes['Measurement']['pav96:measurement:new-id']
        self.assertNotIn('normalized_value', m)
        self.assertNotIn('normalized_unit', m)
        self.assertEqual(m['normalization_status'], 'unit_not_comparable')
        self.assertEqual(len(p.nodes['ReportedValue']), 1)
        self.assertEqual(len(p.nodes['Compound']), 0)
        self.assertEqual(p.nodes['Sample']['pav96:sample:new-sample']['kind'], 'unresolved')

    def test_duplicate_new_id_has_one_fact_and_multiple_evidence_links(self):
        new = row(measurement_id='new', sample_id='new')
        p, _ = build_catalog([new, dict(new, catalog_row='3')], baseline())
        self.assertEqual(len(p.nodes['Measurement']), 1)
        self.assertEqual(len(p.nodes['Condition']), 1)
        self.assertEqual(len(p.edges['CatalogEntry', 'HAS_EVIDENCE', 'Measurement']), 2)
        with self.assertRaisesRegex(ValueError, 'Conflicting Measurement'):
            build_catalog([new, dict(new, value='0,3')], baseline())
        for change in (dict(sample_id='other'), dict(source_identifier='10.1000/other'), dict(property_code='hlb')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'Conflicting Measurement'):
                build_catalog([new, dict(new, **change)], baseline())

    def test_inconsistent_normalization_rejected(self):
        for change in (dict(value='', unit='mol/L'), dict(normalization_status='unit_not_comparable'),
                       dict(normalization_status='typo')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                build_catalog([row(measurement_id='new', **change)], baseline())

    def test_catalogue_only_does_not_invent_measurements(self):
        r = row(record_kind='catalog_only', measurement_id='', property_code='', value='')
        p, _ = build_catalog([r], baseline())
        self.assertEqual(len(p.nodes['CatalogEntry']), 1)
        self.assertEqual(len(p.nodes['Measurement']), 0)
        self.assertEqual(len(p.nodes['Compound']), 0)

    def test_schema_and_unknown_kind_rejected(self):
        missing = row()
        del missing['unit']
        for r in (missing, row(record_kind='magic')):
            with self.assertRaises(ValueError):
                build_catalog([r], baseline())

    def test_dangling_reference_rejected(self):
        p = Plan()
        p.edge(('Sample', 'missing'), 'HAS_MEASUREMENT', ('Measurement', 'missing'))
        with self.assertRaisesRegex(ValueError, 'Missing endpoint'):
            p.validate()

    def test_active_wal_rejected(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'source.sqlite'
            sqlite3.connect(path).close()
            Path(str(path) + '-wal').write_bytes(b'active WAL')
            with self.assertRaisesRegex(ValueError, 'WAL'):
                with read_snapshot(path):
                    pass


if __name__ == '__main__':
    unittest.main()
