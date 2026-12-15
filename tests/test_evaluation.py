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


    @patch("assistant.planner.httpx.post")
    def test_local_router_and_timeout_fallback(self, post):
        import httpx
        from assistant.planner import plan_message, rules

        message = "前面要的东西什么时候送来"
        reply = {"tasks": [{"kind": "requests", "text": message, "params": {}}]}
        post.return_value.json.return_value = {"choices": [{"message": {"content": json.dumps(reply)}}]}
        settings = {"HOTEL_QWEN_URL": "http://127.0.0.1:11434/v1/chat/completions",
                    "HOTEL_QWEN_MODEL": "qwen2.5:latest", "HOTEL_QWEN_KEY": "", "HOTEL_DEEPSEEK_URL": ""}
        with patch.dict("os.environ", settings):
            self.assertEqual(plan_message(message).tasks[0].kind, "requests")
            request = post.call_args.kwargs
            self.assertEqual(request["json"]["model"], "qwen2.5:latest")
            self.assertEqual(request["headers"], {})
            self.assertFalse(request["trust_env"])
            self.assertEqual(request["timeout"].read, 60)
            self.assertEqual(request["timeout"].connect, 2)
            post.side_effect = httpx.ReadTimeout("cold start")
            self.assertEqual(plan_message(message), rules(message))
            self.assertEqual(plan_message("送两瓶水").tasks[0].kind, "room")
            self.assertEqual(post.call_count, 2)
