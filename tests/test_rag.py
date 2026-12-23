"""Deterministic RAG checks: model and graph responses are substituted, no services needed."""
import json
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from graph_search.models import SearchPage, SearchParams
from llm.client import LLMError
from llm.schemas import Filters, SearchPlan, validate_clarification, validate_filters
from rag.main import app
from rag.pipeline import Pipeline, evidence_line

CAPABILITIES = {'properties': [{'code': 'cmc', 'units': ['mol/L']}], 'media': ['water'],
                'unsupported': ['aggregates'], 'filters': SearchParams.model_json_schema()}


def filters(**changes):
    data = dict(q=None, property='cmc', unit='mol/L', value_min=None, value_max=.001,
                medium='water', temperature_min=20., temperature_max=30., limit=3)
    return Filters(**{**data, **changes})


def plan(**changes):
    return SearchPlan(action='search', filters=filters(**changes), clarification=None, reason=None).model_dump_json()


def measurement(uid='legacy:Measurement:1', calculated=False):
    return dict(measurement_uid=uid, sample={'uid': 'sample:1', 'name': 'Demo'}, components=[],
                sample_name_reported=None, property_code='cmc', value=.001, unit='mol/L',
                normalization_status='reported_unit', is_calculated=calculated,
                record_kind='measurement', source_locator='Table 1',
                conditions=[{'uid': 'condition:1', 'medium': 'water', 'temperature_c': 25}],
                sources=[{'uid': 'source:1', 'identifier': 'demo-source'}],
                catalog_evidence=[], reported_values=[], name_matches=[])


QUESTION = 'Найди три измерения ККМ не выше 0,001 mol/L в воде при 20–30 °C'
GOOD_ANSWER = json.dumps({
    'opening': 'Нашлось одно измерение ККМ при 20–30 °C.',
    'note': 'Раскройте строку измерения, чтобы проверить условия и исходную запись.',
    'follow_up': 'Хотите посмотреть источники этих данных?',
})


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.llm = Mock()
        self.search = Mock()
        self.page = {'limit': 3, 'offset': 0, 'items': [measurement()], 'has_more': False,
                     'applied_filters': {'property': 'cmc', 'unit': 'mol/L', 'limit': 3}}
        self.search.capabilities.return_value = CAPABILITIES
        self.search.measurements.return_value = self.page
        self.pipeline = Pipeline(search=self.search, llm=self.llm)

    def test_full_path_returns_evidence_and_applied_filters(self):
        self.llm.chat.side_effect = [plan(), GOOD_ANSWER]
        result = self.pipeline.run(QUESTION)
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(result['answer_mode'], 'llm')
        self.assertEqual(result['items'], SearchPage.model_validate(self.page).model_dump(mode='json')['items'])
        self.assertEqual(result['filters'], self.page['applied_filters'])
        self.assertEqual(self.search.measurements.call_args.args[0].value_max, .001)

    def test_clarification_does_not_run_graph_search(self):
        self.llm.chat.return_value = SearchPlan(action='clarify', filters=None, reason='missing_threshold',
                                                clarification='Какой порог ККМ?').model_dump_json()
        result = self.pipeline.run('Найди ПАВы с низкой ККМ')
        self.assertEqual(result['status'], 'clarification')
        self.search.capabilities.assert_called_once_with()
        self.search.measurements.assert_not_called()

    def test_lost_numeric_filter_is_repaired_before_search(self):
        self.llm.chat.side_effect = [plan(value_max=None), plan(), GOOD_ANSWER]
        result = self.pipeline.run(QUESTION)
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(self.llm.chat.call_count, 3)
        self.search.measurements.assert_called_once()

    def test_invalid_json_never_becomes_an_unfiltered_search(self):
        self.llm.chat.return_value = '{invalid'
        result = self.pipeline.run(QUESTION)
        self.assertEqual(result['status'], 'clarification')
        self.assertEqual(self.llm.chat.call_count, 2)
        self.search.capabilities.assert_called_once_with()
        self.search.measurements.assert_not_called()

    def test_empty_results_skip_answer_generation(self):
        self.page['items'] = []
        self.llm.chat.return_value = plan()
        result = self.pipeline.run(QUESTION)
        self.assertEqual(result['status'], 'empty')
        self.assertEqual(self.llm.chat.call_count, 1)

    def test_model_cannot_claim_absence_before_search(self):
        self.page['items'] = []
        invented = SearchPlan(action='clarify', filters=None, reason='ambiguous_property',
                             clarification='Вещество не найдено в базе').model_dump_json()
        repaired = plan(q='UnknownName', unit=None, value_max=None,
                        medium=None, temperature_min=None, temperature_max=None)
        self.llm.chat.side_effect = [invented, repaired]
        result = self.pipeline.run('Найди измерения ККМ для UnknownName')
        self.assertEqual(result['status'], 'empty')
        self.assertEqual(self.search.measurements.call_args.args[0].q, 'UnknownName')

    def test_invented_requirement_to_name_a_substance_is_repaired(self):
        refusal = SearchPlan(action='clarify', filters=None, reason='ambiguous_property', clarification=
            'Для поиска необходимо явно назвать ПАВ, эмульгатор или продукт.').model_dump_json()
        self.llm.chat.side_effect = [refusal, plan(), GOOD_ANSWER]
        result = self.pipeline.run(QUESTION)
        self.assertEqual(result['status'], 'answered')
        self.assertEqual(self.llm.chat.call_count, 3)
        self.assertIsNone(self.search.measurements.call_args.args[0].q)

    def test_clarification_can_ask_for_a_property_name(self):
        validate_clarification('Укажите название свойства: ККМ или межфазное натяжение?')

    def test_unsupported_filter_explanation_comes_from_code(self):
        self.llm.chat.return_value = SearchPlan(action='clarify', filters=None,
            reason='unsupported_condition', clarification='Укажите свойство, которого якобы нет в вопросе').model_dump_json()
        result = self.pipeline.run('Найди измерения ККМ при солёности 1000 mg/L и pH 7')
        self.assertIn('pH', result['answer'])
        self.assertIn('солёности', result['answer'])
        self.assertNotIn('якобы', result['answer'])
        self.search.capabilities.assert_called_once_with()
        self.search.measurements.assert_not_called()

    def test_bad_citations_missing_values_or_model_failure_use_graph_fallback(self):
        bad_answers = [json.dumps({'results': [{'measurement_uid': 'fake', 'text': 'Invented'}]}),
                       json.dumps({'results': [{'measurement_uid': 'legacy:Measurement:1', 'text': '[legacy:Measurement:1]'}]}),
                       LLMError('unavailable')]
        for answer in bad_answers:
            with self.subTest(answer=answer):
                self.llm.chat.side_effect = [plan(), answer]
                result = self.pipeline.run(QUESTION)
                self.assertEqual(result['answer_mode'], 'template')
                self.assertIn('0.001 mol/L', result['answer'])
                self.assertIn('[legacy:Measurement:1]', result['answer'])
                self.assertTrue(result['warnings'])

    def test_missing_or_changed_names_properties_and_units_use_graph_fallback(self):
        text = 'Demo: cmc = 0.001 mol/L'
        for missing in ('Demo', 'cmc', 'mol/L'):
            with self.subTest(missing=missing):
                bad = json.dumps({'results': [{'measurement_uid': 'legacy:Measurement:1',
                                              'text': text.replace(missing, 'Other')} ]})
                self.llm.chat.side_effect = [plan(), bad]
                result = self.pipeline.run(QUESTION)
                self.assertEqual(result['answer_mode'], 'template')
                self.assertIn('Demo: cmc = 0.001 mol/L', result['answer'])

    def test_all_calculation_states_and_catalogue_evidence_survive(self):
        for flag in (True, False, None):
            self.page['items'][0]['is_calculated'] = flag
            self.page['items'][0]['catalog_evidence'] = [{'uid': 'catalog:1', 'match_type': 'analogue'}]
            self.llm.chat.side_effect = [plan(), LLMError('fallback')]
            result = self.pipeline.run(QUESTION)
            self.assertIs(result['items'][0]['is_calculated'], flag)
            self.assertIn('analogue', result['answer'])

    def test_context_limit_is_visible_and_not_presented_as_complete(self):
        self.page['has_more'] = True
        self.llm.chat.side_effect = [plan(limit=100), GOOD_ANSWER]
        result = self.pipeline.run(QUESTION.replace('три', '100'))
        self.assertEqual(self.search.measurements.call_args.args[0].limit, 10)
        self.assertTrue(result['warnings'])
        self.assertIn('часть', result['answer'])

    def test_filters_reject_invented_values_names_and_unsupported_units(self):
        cases = [filters(q='три'), filters(q='Absent'), filters(value_max=.002),
                 filters(property='unknown'), filters(unit='mM'), filters(temperature_min=40)]
        for params in cases:
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_filters(params, QUESTION, CAPABILITIES)

    def test_default_page_size_cannot_hide_a_lost_numeric_threshold(self):
        with self.assertRaises(ValueError):
            validate_filters(filters(value_max=None, temperature_min=None, temperature_max=None),
                             'Найди ККМ не выше 3 mol/L в воде', CAPABILITIES)

    def test_fallback_preserves_missing_conditions_and_reference_match(self):
        row = measurement(calculated=None)
        row['conditions'] = [{'medium': None, 'temperature_c': None}]
        row['catalog_evidence'] = [{'match_type': 'family', 'reference_match_type': 'representative_or_analogue'}]
        answer = evidence_line(row)
        self.assertIn('температура не указана', answer)
        self.assertNotIn('None', answer)
        self.assertIn('representative_or_analogue', answer)

    def test_llm_filter_names_are_supported_by_graph_contract(self):
        self.assertLessEqual(set(Filters.model_fields), set(SearchParams.model_fields))


class RagHttpTests(unittest.TestCase):
    def setUp(self):
        self.pipeline = Mock()
        store = patch('rag.main.GraphStore')
        store.start()
        self.addCleanup(store.stop)
        factory = patch('rag.main.Pipeline', return_value=self.pipeline)
        factory.start()
        self.addCleanup(factory.stop)
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_web_form_and_invalid_input(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Отправить', response.text)
        for body in ({'question': ' '}, {'question': 'x', 'unknown': 1}):
            self.assertEqual(self.client.post('/ask', json=body).status_code, 422)
        self.pipeline.run.assert_not_called()

    def test_health_and_dependency_failure(self):
        self.pipeline.llm.available.return_value = True
        self.pipeline.llm.model = 'test-model'
        self.assertEqual(self.client.get('/health').json()['model'], 'test-model')
        self.pipeline.llm.available.side_effect = LLMError('Ollama недоступна')
        self.assertEqual(self.client.get('/health').status_code, 503)
        self.pipeline.run.side_effect = LLMError('Ollama недоступна')
        self.assertEqual(self.client.post('/ask', json={'question': 'Test'}).status_code, 503)
        self.pipeline.run.side_effect = HTTPException(503, 'Graph unavailable')
        self.assertEqual(self.client.post('/ask', json={'question': 'Test'}).status_code, 503)

    def test_busy_request_is_rejected(self):
        app.state.lock.acquire()
        try:
            self.assertEqual(self.client.post('/ask', json={'question': 'Test'}).status_code, 429)
        finally:
            app.state.lock.release()
        self.pipeline.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
