"""Read-only scenarios for the current snapshot and standalone numeric checks."""

import os
import unittest

from fastapi.testclient import TestClient
from rag.main import app
from rag.analytics import estimate
from rag.selection import parse, accepts, IFT


class CriteriaTests(unittest.TestCase):
    def test_ranges(self):
        p = parse(
            "ПАВ при 20–30 г/л с МФН менее 0,1 мН/м при температуре от 20 до 60 °C"
        )
        self.assertEqual(p["salt"], {"ge": 20000, "le": 30000})
        self.assertFalse(accepts(0.1, p[IFT]))
        self.assertFalse(accepts(None, p["temp"]))
        self.assertTrue(accepts(60, p["temp"]))
        self.assertEqual(parse("МФН до значения 0,1 мН/м")[IFT], {"le": 0.1})
        self.assertEqual(
            parse("ККМ для Tween 20 при минерализации 1000 мг/л")["names"], ["tween 20"]
        )

    def test_invalid(self):
        for q in [
            "МФН от 2 до 1 мН/м",
            "МФН менее 1",
            "при минерализации 30",
            "МФН при температуре 5",
        ]:
            with self.assertRaises(ValueError, msg=q):
                parse(q)

    def test_interpolation(self):
        rows = [{"conc": x, "value": 10**x} for x in range(1, 4)]
        self.assertAlmostEqual(estimate(rows, 1.5, False)["value"], 10**1.5)
        self.assertIsNone(estimate(rows, 2, False))
        self.assertIsNone(estimate(rows, 4, False))
        self.assertIsNone(estimate(rows, 6, True))
        self.assertAlmostEqual(estimate(rows, 3.5, True)["value"], 10**3.5)


@unittest.skipUnless(os.getenv("NEO4J_SEARCH_INTEGRATION") == "1", "read-only v2 graph")
class ProjectTests(unittest.TestCase):
    def test_multiple_synthesis_routes(self):
        result = self.ask("Найди ПАВ с несколькими маршрутами синтеза")
        self.assertTrue(result["items"])
        for g in result["items"]:
            self.assertIn(":Sample:", g["id"])
            self.assertGreaterEqual(len(set(g["routes"])), 2)
            self.assertEqual(len(g["routes"]), len(set(g["routes"])))
            links = self.client.get("/samples/" + g["id"] + "/routes").json()
            self.assertEqual(set(g["routes"]), {r["id"] for r in links})
        catalog = self.ask(
            "Найди ПАВ с несколькими маршрутами синтеза в каталоге ПАВ96"
        )
        self.assertTrue(catalog["items"])
        self.assertTrue(all(g.get("catalog") for g in catalog["items"]))

    def setUp(self):
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def ask(self, q, ctx=None):
        r = self.client.post("/ask", json={"question": q, "context": ctx})
        self.assertEqual(r.status_code, 200, r.text[:100])
        return r.json()

    def test_catalog_and_context(self):
        a = self.ask(
            "Показать структуры ПАВ, способные снижать МФН в воде с минерализацией 30 г/л до значения 0,1 мН/м"
        )
        self.assertEqual(a["summary"]["total"], 35)
        self.assertEqual(a["summary"]["samples"], 12)
        self.assertEqual(
            [g["score"] for g in a["items"]], sorted(g["score"] for g in a["items"])
        )
        b = self.ask("Для каких из них известен синтез?", a["context"])
        self.assertEqual(len(b["items"]), 2)
        self.assertEqual(len(b["routes"]), 5)
        c = self.ask("Покажи второй подробнее", b["context"])
        self.assertEqual(c["items"][0]["id"], b["items"][1]["id"])
        self.assertEqual(
            self.client.post(
                "/ask",
                json={"question": "Покажи второй подробнее", "context": "invalid"},
            ).status_code,
            422,
        )
        self.assertEqual(len(self.ask("Синтез C12E0SO4Na")["routes"]), 4)
        self.assertEqual(len(self.ask("Все маршруты синтеза")["routes"]), 139)

    def test_compatibility_and_pour(self):
        self.assertEqual(
            self.ask("Совместимость при 22,79564 г/л")["summary"]["total"], 32
        )
        self.assertEqual(
            self.ask("Совместимость при 22,79564 г/л и 60 °C")["status"], "empty"
        )
        a = self.ask("Температура застывания при 30 г/л")
        self.assertFalse(a["items"])
        self.assertEqual(len(a["notes"]), 7)
        self.assertEqual(
            self.ask("ККМ C12E0SO4Na при минерализации 11,688 г/л")["summary"]["total"],
            15,
        )

    def test_analysis(self):
        a = self.ask("Эффективная концентрация APG при 30 г/л для МФН до 0,0005 мН/м")
        g = a["items"][0]
        self.assertEqual(len(g["curve"]), 8)
        self.assertEqual(g["effective"], [x for x, y in g["curve"] if y <= 0.0005])
        self.assertTrue(self.ask("Область применения анионных ПАВ")["items"])
        a = self.ask("Раздели МФН по происхождению данных при 50 г/л")
        self.assertTrue(a["predictions"])
        self.assertTrue(
            all(v["exclude_structure"] for s in a["predictions"] for v in s["points"])
        )
        self.assertTrue(
            self.client.get("/research/" + a["context"] + "/xlsx").content.startswith(
                b"PK"
            )
        )
        for method, x in [
            ("Прогноз", "0,6"),
            ("Интерполируй", "0,6"),
            ("Экстраполируй", "2,1"),
        ]:
            d = self.ask(f"{method} МФН APG при 30 г/л, 30 °C и {x}%")
            self.assertGreater(d["items"][0]["prediction"]["value"], 0)
