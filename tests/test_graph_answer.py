"""Regressions for graph evidence expansion, abstention, and source binding."""

import unittest
from unittest.mock import Mock, patch

from assistant.graph_answer import GraphAnswer
from assistant.knowledge import GroundedAnswer


FLOOR = {
    "chunk_id": "f:1:1", "title": "餐厅楼层", "content": "餐厅在一层。",
    "facet": "floor", "entity_id": "restaurant", "slot": "", "fact": ["一层"],
}
HOURS = {
    "chunk_id": "f:1:2", "title": "早餐时段", "content": "早餐从 07:00 到 10:00。",
    "facet": "hours", "entity_id": "restaurant", "slot": "早餐", "fact": ["07:00", "10:00"],
}


class GraphAnswerTest(unittest.TestCase):
    def setUp(self):
        self.search = Mock(hotel_id="demo-qingdao")
        self.search.retrieve.return_value = [{**HOURS, "aliases": ["早餐"]}]
        self.grounding = Mock()
        self.grounding.select_evidence.return_value = None
        self.answerer = GraphAnswer(self.search, self.grounding)

    def test_expansion_uses_current_scope_and_both_sources(self):
        self.search.store.expand_evidence.return_value = [FLOOR, HOURS]
        answer, rows = self.answerer.answer("早餐在哪层、几点结束？", resident=False)
        self.search.store.expand_evidence.assert_called_once_with(
            "demo-qingdao", [HOURS["chunk_id"]], resident=False, scope=None,
        )
        self.assertEqual(rows, [FLOOR, HOURS])
        self.assertIn("一层", answer)
        self.assertIn("10:00", answer)

    def test_missing_location_and_conflicting_locations_abstain(self):
        question = "早餐在哪层、几点结束？"
        scenarios = [[HOURS], [HOURS, FLOOR, {**FLOOR, "chunk_id": "f:2:1", "fact": ["二层"]}]]
        for rows in scenarios:
            with self.subTest(rows=rows):
                self.search.store.expand_evidence.return_value = rows
                self.assertEqual(self.answerer.answer(question, resident=True), ("", []))
        self.grounding.select_evidence.assert_not_called()

    def test_model_outage_does_not_use_hours_for_price(self):
        self.search.store.expand_evidence.return_value = [FLOOR, HOURS]
        self.assertEqual(self.answerer.answer("早餐要另外付费吗？", resident=False), ("", []))

    def test_model_citations_must_be_from_permitted_evidence(self):
        grounding = GroundedAnswer()
        grounding.url, grounding.model = "https://example.invalid", "test-model"
        with patch.object(grounding, "_complete") as complete:
            complete.return_value = '{"citations":["f:1:2"]}'
            self.assertEqual(grounding.select_evidence("问早餐", [HOURS]), ["f:1:2"])
            complete.return_value = '{"citations":["private:1:1"]}'
            self.assertIsNone(grounding.select_evidence("问早餐", [HOURS]))
            complete.return_value = '{"citations":[]}'
            self.assertEqual(grounding.select_evidence("问早餐", [HOURS]), [])
