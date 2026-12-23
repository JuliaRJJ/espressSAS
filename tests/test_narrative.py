import json
import unittest
from unittest.mock import Mock
from rag.narrative import checked, narrative, packet


class NarrativeTests(unittest.TestCase):
    def test_unverified_values(self):
        self.assertFalse(checked("Получено 0,7 мН/м", "0.1"))
        self.assertFalse(checked("Есть Tween", "есть SDS"))
        self.assertTrue(checked("Найдено 0,1 мН/м", "0.1"))

    def test_stream(self):
        llm = Mock()
        questions = ["Значения", "Маршруты", "Измерения"]
        reply = json.dumps(
            dict(
                analysis="Найдено 2 образца.",
                detail="Найдено 2 образца. Еще 9 записей.",
                limits="Ограничение.",
                next="Сравните образцы.",
                questions=["Лишнее", "Значения", "Значения"],
            )
        )
        llm.chat.return_value = reply
        llm.stream.return_value = iter(reply)
        events = list(narrative(llm, {"summary": "2 образца"}, questions))
        self.assertEqual(events[0], {"analysis": "Найдено 2 образца."})
        self.assertFalse(any("detail" in event for event in events))
        self.assertEqual(events[-1]["questions"], questions)

    def test_missing_data(self):
        study = Mock()
        study.db.read.return_value = [{"uid": "a", "hit": "A"}]
        study.facts.return_value = [{"id": "a"}]
        d = dict(
            research=True,
            items=[],
            filters={"names": ["A"], "codes": ["cmc"]},
            status="empty",
            warnings=[],
            summary={},
            answer="",
            routes={},
            predictions=[],
        )
        facts, actions = packet("ККМ для A", d, study)
        self.assertIn("условиях", facts["result_reason"])
        self.assertIn("Покажи измерения ККМ для A", actions)

    def test_synthesis_guard(self):
        llm = Mock()
        actions = ["A", "B", "C"]
        response = json.dumps(
            dict(
                analysis="Найдено 4 маршрута.",
                detail="Реагенты включают кислоту.",
                limits="Ограничение.",
                next="Сравните источники.",
                questions=actions,
            )
        )
        llm.chat.return_value = response
        llm.stream.return_value = iter(response)
        events = list(narrative(llm, {"routes_total": 4}, actions))
        assert not any("detail" in item for item in events)
