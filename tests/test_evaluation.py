"""Keep generated requests separate from training examples and validate model responses."""

import json
import unittest
from unittest.mock import patch

from assistant.evaluate import cases, score
from assistant.planner import model_plan
from assistant.training import dataset


class EvaluationTest(unittest.TestCase):
    def test_synthetic_scenarios(self):
        samples = list(cases())
        self.assertEqual(len({case.message for case in samples}), 240)
        result = score(samples)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["multi_expected"], 150)
        self.assertEqual(result["room_expected"], 90)

    def test_supervised_data_matches_runtime_validation(self):
        samples = list(dataset())
        with patch.dict("os.environ", {"HOTEL_QWEN_URL": "fixture", "HOTEL_QWEN_MODEL": "fixture"}), \
                patch("assistant.planner.httpx.post") as post:
            for row in samples:
                data = json.loads(row["instruction"])
                post.return_value.json.return_value = {"choices": [{"message": {"content": row["output"]}}]}
                plan = model_plan("HOTEL_QWEN", data["message"], data["has_draft"])
                self.assertIsNotNone(plan, data["message"])
            wrong = {"tasks": [{"kind": "room", "text": "送一瓶水", "params": {
                "phrases": ["送一瓶水"], "items": [{"service": "water", "quantity": 9}]}}]}
            post.return_value.json.return_value = {"choices": [{"message": {"content": json.dumps(wrong)}}]}
            self.assertIsNone(model_plan("HOTEL_QWEN", "送一瓶水", False))
