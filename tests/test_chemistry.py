import unittest
from types import SimpleNamespace
from graph_search.chemistry import analyse, criteria, similarity, select, evidence
from rag.selection import parse


class ChemistryTests(unittest.TestCase):
    def test_features(self):
        f, _ = analyse("CC(C)CCc1ccccc1")
        self.assertEqual((f["rings"], f["chain"], f["branched"]), (1, 4, True))
        self.assertEqual(analyse("CCCC(=O)O")[0]["chain"], 3)
        self.assertIsNone(analyse("*CC")[0])

    def test_filters(self):
        self.assertEqual(
            criteria("без ароматических групп C14–C16"),
            {"aromatic": False, "chain": [14, 16]},
        )
        self.assertFalse(criteria("с 30 г/л C12E0SO4Na"))
        self.assertTrue(
            parse("ПАВ с разветвленной цепью и МФН менее 0,1 мН/м")["structure_filter"][
                "branched"
            ]
        )
        self.assertTrue(parse("Ароматические ПАВ с известным синтезом")["required"])
        self.assertTrue(
            criteria("Сравни ароматические и алифатические ПАВ")["compare_aromatic"]
        )

    def test_similarity(self):
        samples = {
            k: dict(components=[dict(smiles=v)])
            for k, v in [("a", "CCO"), ("b", "OCC"), ("c", "CCCCC")]
        }
        samples["mix"] = dict(components=[])
        scores = similarity(samples, "a")
        self.assertEqual(list(scores), ["b", "c"])
        self.assertEqual(scores["b"], 1)

    def test_catalog(self):
        e = dict(
            id="x",
            name="x",
            hydrophobe="C14–C16",
            smiles="CCCC",
            samples=[],
            routes=[],
            head=None,
            formula=None,
        )
        study = SimpleNamespace(catalog={"x": e}, samples={})
        self.assertIn("x", select(study, criteria("каталог C14–C16"), None))
        self.assertFalse(select(study, criteria("каталог C14"), None))
        self.assertEqual(evidence(study, "x")["sources"][0]["features"]["chain"], 4)
