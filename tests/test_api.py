"""HTTP contract and validation; no database required."""
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable

from graph_search.main import app
from graph_search.search import REQUIRED_IMPORTS

READY = [{'uid': uid, 'status': 'complete'} for uid in REQUIRED_IMPORTS]


def item(uid='test:1', calculated=None):
    return dict(measurement_uid=uid, sample=None, components=[],
                sample_name_reported='Test sample', property_code='cmc', value=.001,
                unit='mol/L', normalization_status='reported_unit',
                is_calculated=calculated, record_kind='reported_lab_value',
                conditions=[], sources=[], source_locator=None,
                catalog_evidence=[], reported_values=[])


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.factory = patch('graph_search.main.GraphStore', return_value=self.db)
        self.factory.start()
        self.addCleanup(self.factory.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_bad_parameters_never_reach_database(self):
        cases = [
            ({'value_max': 'abc'}, 'value_max'),
            ({'value_max': 'NaN'}, 'value_max'),
            ({'temperature_min': 'inf'}, 'temperature_min'),
            ({'temperature_min': '30', 'temperature_max': '20'}, 'temperature_min'),
            ({'value_min': '2', 'value_max': '1'}, 'value_min'),
            ({'value_max': '.1'}, 'property'),
            ({'property': 'cmc', 'value_max': '.1'}, 'unit'),
            ({'limit': '101'}, 'limit'), ({'limit': '0'}, 'limit'),
            ({'offset': '-1'}, 'offset'), ({'limit': '1.5'}, 'limit'),
            ({'q': '   '}, 'q'), ({'typo': 'cmc'}, 'typo'),
        ]
        for parameters, field in cases:
            with self.subTest(parameters=parameters):
                response = self.client.get('/measurements', params=parameters)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()['detail'][0]['loc'], ['query', field])
        self.db.read.assert_not_called()

    def test_all_calculation_states_and_nulls_are_preserved(self):
        self.db.read.side_effect = [READY, [item('a', False), item('b', True), item('c')]]
        with self.assertLogs('search_api', level='INFO') as logs:
            response = self.client.get('/measurements')
        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()['items']
        self.assertEqual([r['is_calculated'] for r in rows], [False, True, None])
        self.assertIsNone(rows[-1]['sample'])
        self.assertTrue(any('returned=3' in line for line in logs.output))
        self.assertTrue(any('status=200' in line for line in logs.output))

    def test_empty_page_and_pagination(self):
        self.db.read.side_effect = [READY, []]
        response = self.client.get('/measurements', params={'q': 'absent'})
        self.assertEqual(response.json(), {'items': [], 'limit': 20, 'offset': 0, 'has_more': False,
                                         'applied_filters': {'q': 'absent', 'limit': 20, 'offset': 0}})
        self.db.read.side_effect = [READY, [item('a'), item('b')]]
        response = self.client.get('/measurements', params={'limit': 1, 'offset': 10})
        self.assertEqual([r['measurement_uid'] for r in response.json()['items']], ['a'])
        self.assertTrue(response.json()['has_more'])

    def test_health_and_search_require_both_completed_imports(self):
        for states in ([], READY[:1], [READY[0], {'uid': REQUIRED_IMPORTS[1], 'status': 'loading'}]):
            with self.subTest(states=states):
                self.db.read.side_effect = None
                self.db.read.return_value = states
                self.assertEqual(self.client.get('/health').status_code, 503)
                self.assertEqual(self.client.get('/measurements').status_code, 503)
                self.assertEqual(self.client.get('/properties').status_code, 503)
        self.db.read.return_value = READY
        self.assertEqual(self.client.get('/health').json()['status'], 'ready')

    def test_database_failure_is_logged_and_returns_503(self):
        self.db.read.side_effect = ServiceUnavailable('internal connection details')
        with self.assertLogs('search_api', level='ERROR'):
            response = self.client.get('/measurements')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('internal connection details', response.text)

    def test_properties_and_openapi(self):
        properties = [{'code': 'cmc', 'units': ['mol/L'], 'measurement_count': 3}]
        self.db.read.side_effect = [READY, properties]
        self.assertEqual(self.client.get('/properties').json(), {'items': properties})
        schema = self.client.get('/openapi.json').json()
        parameters = schema['paths']['/measurements']['get']['parameters']
        self.assertIn('value_max', [p['name'] for p in parameters])

    def test_unknown_property_and_unit_are_validation_errors(self):
        properties = [{'code': 'cmc', 'units': ['mol/L']}]
        for params, error_type in (({'property': 'typo'}, 'unknown_property'),
                                   ({'property': 'cmc', 'unit': 'wrong'}, 'unknown_unit')):
            self.db.read.side_effect = [READY, properties]
            response = self.client.get('/measurements', params=params)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()['detail'][0]['type'], error_type)

    def test_capabilities_describe_the_supported_search(self):
        self.db.read.side_effect = [READY, [{'code': 'cmc', 'units': ['mol/L']}], [{'medium': 'water'}]]
        result = self.client.get('/capabilities').json()
        self.assertEqual(result['media'], ['water'])
        self.assertEqual(result['range_bounds'], 'inclusive')
        self.assertIn('temperature_min', result['filters']['properties'])


if __name__ == '__main__':
    unittest.main()
