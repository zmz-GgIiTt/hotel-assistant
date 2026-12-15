"""Offline checks for the labelled routing benchmark and model guardrails."""

import os
import unittest
from unittest.mock import patch

from assistant.benchmark import Sample, check_ollama, compare, load_samples, run
from assistant.evaluate import cases
from assistant.knowledge import normalize
from assistant.planner import Plan, Task, route_with_source, rules
from assistant.training import examples


class BenchmarkTest(unittest.TestCase):
    def test_splits_disjoint_from_templates_and_supervised_examples(self):
        used = {normalize(c.message) for c in cases()}
        used.update(normalize(s) for s, _, _ in examples())
        for split, size, prefix in (("dev", 32, "D"), ("test", 240, "T")):
            samples, checksum = load_samples(split)
            self.assertEqual(len(checksum), 64)
            self.assertEqual([s.id for s in samples], [f"{prefix}{i:03}" for i in range(1, size + 1)])
            for sample in samples:
                key = normalize(sample.message)
                self.assertNotIn(key, used, sample.id)
                used.add(key)

    @patch("assistant.planner.httpx.post", side_effect=AssertionError)
    def test_offline_run_never_calls_model(self, post):
        report = run(load_samples("dev")[0])
        self.assertEqual(report["sources"], {"rules": 32})
        self.assertEqual(report["scores"]["room_exact"], 15)
        self.assertEqual(report["scores"]["unexpected_room"], 0)
        self.assertNotIn("attempts", report)
        post.assert_not_called()

    def test_missing_room_is_different_from_cancel_and_unfilled_quantity(self):
        sample = Sample(id="D100", message="取消草稿", tasks=[{"kind": "room"}],
                        previous={"water": 1}, items={})
        self.assertEqual(compare(sample, rules(sample.message, True))[1], [])
        self.assertEqual(compare(sample, rules("早餐"))[1], ["plan", "items"])
        missing = Sample(id="D101", message="请送矿泉水", tasks=[{"kind": "room"}], items={"water": None})
        self.assertEqual(compare(missing, rules(missing.message))[1], [])
        self.assertEqual(compare(missing, rules("给我一瓶水"))[1], ["items"])
        self.assertEqual(compare(missing, rules("送99瓶水"))[1], ["items"])

    def test_matching_kinds_does_not_hide_lost_dependency_or_wrong_mode(self):
        sample = Sample(id="D102", message="附近哪里吃海鲜，走过去多久", tasks=[
            {"kind": "places"}, {"kind": "route", "after": 0, "params": {"mode": "walking"}}])
        wrong = Plan(tasks=[Task(kind="places", text="海鲜"),
                            Task(kind="route", text="去多久", params={"mode": "driving"})])
        metrics, failed = compare(sample, wrong)
        self.assertEqual(metrics["multi_found"], 2)
        self.assertEqual(failed, ["plan", "fields"])
        wrong.tasks[1].kind = "places"
        self.assertEqual(compare(sample, wrong)[0]["multi_found"], 1)

    @patch("assistant.benchmark.httpx.get")
    def test_live_requires_an_installed_local_model(self, get):
        with patch.dict(os.environ, {"HOTEL_QWEN_MODEL": "qwen2.5:latest", "HOTEL_QWEN_URL": "https://invalid"}):
            with self.assertRaises(ValueError):
                check_ollama()
            get.assert_not_called()
            os.environ["HOTEL_QWEN_URL"] = "http://127.0.0.1:11434/v1/chat/completions"
            get.return_value.json.return_value = {"models": []}
            with self.assertRaises(ValueError):
                check_ollama()
            self.assertFalse(get.call_args.kwargs["trust_env"])


@patch.dict(os.environ, {"HOTEL_QWEN_MODEL": "test", "HOTEL_QWEN_URL": "test", "HOTEL_DEEPSEEK_URL": ""})
class RoutingTest(unittest.TestCase):
    @patch("assistant.planner.model_plan")
    def test_no_draft_on_fee_or_progress_inquiry(self, model):
        for question, kind in (("给我送水要另外付费吗", "hotel"), ("帮忙催一下毛巾", "requests"),
                               ("住店停车能停多久", "hotel"), ("投诉毛巾没送来", "feedback")):
            plan, source = route_with_source(question, True)
            self.assertEqual([t.kind for t in plan.tasks], [kind])
            self.assertEqual(source, "rules")
        model.assert_not_called()
        model.return_value = rules("送两瓶水")
        plan, source = route_with_source("上次拿的东西到哪了")
        self.assertEqual(source, "fallback")
        self.assertEqual(plan.tasks[0].kind, "hotel")

    @patch("assistant.planner.model_plan")
    def test_arrival_context_and_hotel_facilities_skip_model(self, model):
        for question, kind in (("还没到办理入住时间，能寄存行李吗", "hotel"),
                               ("刚才要的浴巾怎么还没到", "requests"),
                               ("客房热水如何打开", "hotel"), ("儿童床怎么借", "hotel")):
            plan, source = route_with_source(question)
            self.assertEqual([t.kind for t in plan.tasks], [kind])
            self.assertEqual(source, "rules")
        model.assert_not_called()

    def test_compound_weather_search_and_duration(self):
        plan = rules("查下雨吗和附近有什么美食，再问走路过去用时多少分钟")
        self.assertEqual([t.kind for t in plan.tasks], ["weather", "places", "route"])
        self.assertEqual(plan.tasks[1].params["near"], "酒店")
        self.assertEqual(plan.tasks[2].after, 1)
        self.assertEqual(plan.tasks[2].params, {"mode": "walking"})
        self.assertEqual(rules("再帮我查栈桥周边景点").tasks[0].params["near"], "栈桥")
        for phrase in ("到小青岛大约需要几分钟", "去小青岛步行有多远", "去小青岛打车时间"):
            self.assertEqual(rules(phrase).tasks[0].params["destination"], "小青岛")

    @patch("assistant.planner.model_plan")
    def test_model_cannot_drop_duplicate_tasks_or_rewrite_room_quantities(self, model):
        model.return_value = rules("今天天气，推荐附近景点")
        _, source = route_with_source("今天天气，明天天气，想出门逛逛")
        self.assertEqual(source, "fallback")
        model.return_value = rules("推荐附近景点，送一瓶水")
        plan, source = route_with_source("想出门逛逛，再送两瓶水", True)
        self.assertEqual(source, "qwen")
        self.assertEqual(plan.tasks[1].params["phrases"], ["再送两瓶水"])

    @patch("assistant.planner.model_plan")
    def test_attempts_include_rejected_results(self, model):
        model.side_effect = [rules("现在天气"), None]
        cases = [Sample(id=key, message=msg, tasks=[{"kind": "weather"}])
                 for key, msg in (("D100", "风大吗"), ("D101", "外头冷不冷"))]
        result = run(cases, live=True)
        self.assertEqual(result["sources"], {"qwen": 1, "fallback": 1})
        self.assertEqual(result["failures"], {"D101": ["plan"]})
        self.assertEqual(len(result["attempts"]), 2)
        self.assertLessEqual(result["latency_ms"]["p50"], result["latency_ms"]["p95"])
