"""Opt-in search checks against the existing graph; no writes or reimports."""
import os
import unittest

from graph_search.db import GraphStore
from graph_search.models import SearchParams
from graph_search.search import health, measurements


@unittest.skipUnless(os.getenv('NEO4J_SEARCH_INTEGRATION') == '1',
                     'Set NEO4J_SEARCH_INTEGRATION=1 for read-only graph checks')
class LiveSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = GraphStore()
        cls.addClassCleanup(cls.db.close)
        if health(cls.db)['status'] != 'ready':
            raise RuntimeError('Complete both imports before testing search')

    def test_range_against_independent_python_filter(self):
        # Fetch facts without search filters, then compute the expected page in Python.
        facts = self.db.read('''
            MATCH (m:Measurement)-[:MEASURES_PROPERTY]->(p:Property)
            RETURN m.uid AS uid, m.normalized_value AS value,
                   m.normalized_unit AS unit, p.code AS property,
                   [(m)-[:HAS_CONDITION]->(c) | properties(c)] AS conditions
        ''')
        expected = sorted({r['uid'] for r in facts
            if r['property'] == 'cmc' and r['unit'] == 'mol/L'
            and r['value'] is not None and r['value'] <= .001
            and any(c.get('medium', '').lower() == 'water'
                    and c.get('temperature_c') is not None
                    and 20 <= c['temperature_c'] <= 30 for c in r['conditions'])})
        params = SearchParams(property='cmc', unit='mol/L', value_max=.001,
                              medium='WATER', temperature_min=20, temperature_max=30, limit=100)
        result = measurements(self.db, params)
        self.assertEqual([r['measurement_uid'] for r in result['items']], expected[:100])
        self.assertEqual(result['has_more'], len(expected) > 100)
        self.assertTrue(expected, 'The supplied snapshot should contain matching cmc measurements')

    def test_name_search_all_states_and_sampleless_lab_values(self):
        for calculated in (False, True, None):
            witnesses = self.db.read('''
                MATCH (m:Measurement)-[:MEASURES_PROPERTY]->(p)
                WHERE ($calculated IS NULL AND m.is_calculated IS NULL)
                   OR m.is_calculated = $calculated
                OPTIONAL MATCH (s:Sample)-[:HAS_MEASUREMENT]->(m)
                RETURN m.uid AS uid, p.code AS property,
                       coalesce(s.name, m.sample_name_reported) AS name
                ORDER BY m.uid LIMIT 1
            ''', {'calculated': calculated})
            self.assertTrue(witnesses)
            witness = witnesses[0]
            result = measurements(self.db, SearchParams(q=witness['name'],
                                  property=witness['property'], limit=100))
            found = {r['measurement_uid']: r for r in result['items']}
            self.assertIn(witness['uid'], found)
            self.assertIs(found[witness['uid']]['is_calculated'], calculated)
            if calculated is None:
                self.assertIsNone(found[witness['uid']]['sample'])

    def test_catalogue_and_component_names_paging_and_literal_input(self):
        for query in (
            'MATCH (c:CatalogEntry)-[:HAS_EVIDENCE]->(m:Measurement) RETURN c.name AS name, m.uid AS uid ORDER BY m.uid LIMIT 1',
            'MATCH (c:Compound)<-[:HAS_COMPONENT]-(:Sample)-[:HAS_MEASUREMENT]->(m) RETURN c.name AS name, m.uid AS uid ORDER BY m.uid LIMIT 1',
        ):
            witness = self.db.read(query)[0]
            result = measurements(self.db, SearchParams(q=witness['name'].upper(), limit=100))
            self.assertIn(witness['uid'], [r['measurement_uid'] for r in result['items']])
        first = measurements(self.db, SearchParams(limit=2))
        second = measurements(self.db, SearchParams(limit=2, offset=2))
        self.assertTrue(first['has_more'])
        self.assertTrue(set(r['measurement_uid'] for r in first['items']).isdisjoint(
                        r['measurement_uid'] for r in second['items']))
        self.assertEqual(measurements(self.db, SearchParams(q="' OR true //"))['items'], [])


if __name__ == '__main__':
    unittest.main()
