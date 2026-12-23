"""The 15 agreed questions, tested through real HTTP, Ollama and graph search."""
import json
import os
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler, Request

CASES = json.loads(Path(__file__).with_name('rag_cases.json').read_text())


@unittest.skipUnless(os.getenv('RAG_INTEGRATION') == '1',
                     'Set RAG_INTEGRATION=1 for real HTTP + Ollama checks')
class LiveRagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = os.getenv('RAG_TEST_URL', 'http://127.0.0.1:8080')
        cls.search_url = os.getenv('SEARCH_TEST_URL', cls.url)
        cls.http = build_opener(ProxyHandler({}))
        if cls.get(cls.url + '/health')['status'] != 'ready':
            raise RuntimeError('Start Compose and Ollama before testing')
        cls.properties = {p['code']: p for p in cls.get(cls.search_url + '/properties')['items']}

    @classmethod
    def get(cls, url):
        with cls.http.open(url, timeout=30) as response:
            return json.load(response)

    def ask(self, question):
        request = Request(self.url + '/ask', data=json.dumps({'question': question}).encode(),
                          headers={'Content-Type': 'application/json'})
        # A browser request may already be running. Never retry a semantic failure.
        for attempt in range(16):
            try:
                with self.http.open(request, timeout=300) as response:
                    return json.load(response)
            except HTTPError as exc:
                if exc.code != 429 or attempt == 15:
                    raise
                exc.close()
                time.sleep(2)

    def test_fifteen_questions(self):
        report = []
        output = Path(os.getenv('RAG_REPORT', 'reports/rag_checks.json'))
        output.parent.mkdir(parents=True, exist_ok=True)
        for case in CASES:
            with self.subTest(id=case['id'], question=case['question']):
                start = time.monotonic()
                result = self.ask(case['question'])
                report.append({'id': case['id'], 'question': case['question'],
                               'seconds': round(time.monotonic() - start, 2), 'response': result})
                output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
                print(f"\n{case['id']:02}: {result['status']}, {len(result['items'])} records, "
                      f"{result['answer_mode']}, {report[-1]['seconds']}s", flush=True)
                self.assertEqual(result['status'], case['status'], result)
                for key, value in case.get('filters', {}).items():
                    self.assertEqual(result['filters'].get(key), value, (key, result))
                if case.get('research'):
                    self.assertTrue(result['research'])
                    if case['status']=='answered':
                        self.assertTrue(result['items'])
                        for g in result['items']:
                            self.assertEqual({r['code'] for r in g['rows']},set(case['filters']['codes']))
                    else:
                        self.assertFalse(result['items'])
                    continue
                if case['status'] == 'clarification':
                    self.assertEqual(result['plan']['action'], 'clarify')
                    self.assertEqual(result['plan']['reason'], case['reason'])
                    self.assertEqual(result['items'], [])
                    self.assertTrue(any(word in result['answer'].casefold() for word in case['mentions']), result)
                    continue
                self.assertEqual(result['plan']['action'], 'search')
                if case.get('requested_limit'):
                    self.assertEqual(result['plan']['filters']['limit'], case['requested_limit'])
                    self.assertTrue(result['warnings'], result)
                # Compare retrieval against a direct request with hand-written expected filters.
                expected_filters = {k: v for k, v in case['filters'].items() if v is not None}
                expected_filters.setdefault('limit', 10)
                expected = self.get(self.search_url + '/measurements?' + urlencode(expected_filters))
                self.assertEqual([r['measurement_uid'] for r in result['items']],
                                 [r['measurement_uid'] for r in expected['items']])
                self.assertEqual(result['has_more'], expected['has_more'])
                if result['has_more']:
                    self.assertIn('Показана часть', result['answer'])
                for row in result['items']:
                    name = (row.get('sample') or {}).get('name') or row.get('sample_name_reported') or row['measurement_uid']
                    prop = self.properties[row['property_code']]
                    self.assertIn(name, result['answer'])
                    self.assertIn(prop['name'] or prop['code'], result['answer'])
                    value = format(row['value'], '.8g') if row['value'] is not None else 'не указано'
                    self.assertIn(value, result['answer'])
                    self.assertIn(row['unit'] or '', result['answer'])
                    self.assertIn('[' + row['measurement_uid'] + ']', result['answer'])
                    self.assertTrue(row['sources'], row)


if __name__ == '__main__':
    unittest.main()
