"""Regression cases for cards, aliases and graph pagination. No imports or writes."""
import os
import unittest
from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient

from graph_search.names import variants
from rag.intents import direct_plan
from rag.main import app


class IntentTests(unittest.TestCase):
    def test_names(self):
        for name in ['Tween 20', 'TWEEN20', 'Твин-20', 'Полисорбат 20']:
            self.assertIn('tween-20', variants(name))
            self.assertNotIn('tween-80', variants(name))
        self.assertNotIn('12312', variants('12-3-12'))
        self.assertIn('151-21-3', variants('SDS'))

    def test_direct_cards_preserve_names(self):
        for text, intent, name in [
            ('Расскажи про Tween 20', 'profile', 'Tween 20'),
            ('Какая молекулярная масса у SDS?', 'compound', 'SDS'),
            ('Какие свойства известны для Tween?', 'properties', 'Tween'),
            ('Покажи источники для C10C(C)PhSO3Na', 'sources', 'C10C(C)PhSO3Na'),
            ('Какие ПАВ в статье 10.6028/nbs.nsrds.36?', 'samples', None),
        ]:
            plan = direct_plan(text)
            self.assertEqual((plan.intent, plan.filters.q), (intent, name))
        self.assertIsNone(direct_plan('Покажи свойства SDS при 25 °C'))
        self.assertIsNone(direct_plan('Покажи 5 измерений ККМ при 20–30 °C'))


@unittest.skipUnless(os.getenv('NEO4J_SEARCH_INTEGRATION') == '1', 'read-only Neo4j checks')
class ExploreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)

    def get(self, url, **params):
        r = self.client.get(url, params=params)
        self.assertEqual(r.status_code, 200, r.text[:200])
        return r.json()

    def test_tween(self):
        for name in ('Tween 20', 'Tween-20', 'Tween20', 'Твин 20', 'Polysorbate 20'):
            page = self.get('/explore', q=name)
            self.assertEqual({row['sample']['name'] for row in page['items']}, {'Tween-20'})
        self.assertGreater(self.get('/explore', q='Tween')['summary']['samples'], 1)
        self.assertTrue(self.get('/explore', q='SDS')['items'])

    def test_filtered_counts_and_page(self):
        args = dict(property='cmc', temperature_min=20, temperature_max=30)
        sample = 'legacy:Sample:579'
        summary = self.get('/explore', limit=5, **args)['summary']
        self.assertEqual((summary['matching'][sample], summary['totals'][sample]), (27,42))
        page = self.get('/samples', limit=10, **args)
        self.assertEqual(len({r['sample']['uid'] for r in page['items']}), 10)
        ids = [row['measurement_uid'] for offset in (0,10,20)
               for row in self.get('/samples/'+sample+'/measurements', offset=offset,limit=10,**args)['items']]
        self.assertEqual(len(ids),27)
        self.assertEqual(len(set(ids)),27)
        profile = self.get('/samples/'+sample)
        self.assertEqual(profile['components'][0]['formula'],'C18H29NaO3S')
        src = profile['sources'][0]['source']['uid']
        self.assertTrue(self.get('/sources/'+src+'/samples'))
        self.assertEqual(self.get('/measurements/'+ids[0])['sample']['uid'],sample)

    def test_files(self):
        png = self.client.get('/compounds/legacy:Compound:579/structure.png')
        self.assertTrue(png.content.startswith(b'\x89PNG'))
        data = self.client.get('/export', params={'q':'Tween 20'}).content
        with ZipFile(BytesIO(data)) as book:
            self.assertIn(b'Tween-20', book.read('xl/sharedStrings.xml'))
