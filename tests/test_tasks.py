"""Integration tests for the task graph, with isolated rooms and offline map results."""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from assistant.planner import Plan, plan_message
from assistant.service import Assistant
from backend.store import Problem, Store


PLACES = [{"id": "A", "name": "栈桥", "coordinates": [120.32, 36.06]},
          {"id": "B", "name": "小青岛", "coordinates": [120.33, 36.05]}]


class TasksTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "test.sqlite3")
        self.store.seed_demo("demo")
        self.token = self.store.exchange("demo")
        self.assistant = Assistant(self.store, True)
        self.assistant.travel.origin = "五四广场"
        self.query = Mock()
        self.assistant.travel.query = self.query

    def chat(self, message):
        return self.assistant.chat({"message": message}, self.token)

    def tickets(self):
        with self.store.connection() as db:
            return self.store.list_requests(db)

    def test_parallel_trip_room_resumption_and_confirmation(self):
        barrier = threading.Barrier(2, timeout=4)
        room = self.assistant.room.respond

        def simultaneous_room(*args):
            barrier.wait()
            return room(*args)

        def search(*args, **kwargs):
            barrier.wait()
            return {"summary": "景点", "places": PLACES}

        self.query.side_effect = search
        with patch.object(self.assistant.room, "respond", simultaneous_room):
            first = self.chat("帮我找个附近适合带孩子去的景点，看看打车要多久，再送两瓶水到房间。")
        self.assertEqual([t["status"] for t in first["tasks"]], ["done", "waiting", "confirmation"])
        self.assertEqual(first["tasks"][1]["depends_on"], 0)
        original = first["tasks"][2]["result"]["draft"]
        self.query.side_effect = TimeoutError()
        second = self.chat("就第二个，水改成三瓶")
        self.assertEqual([t["status"] for t in second["tasks"]], ["failed", "confirmation"])
        self.assertEqual(self.query.call_args.args[1]["coordinates"], PLACES[1]["coordinates"])
        self.assertEqual(self.query.call_args.kwargs["mode"], "driving")
        latest = second["tasks"][1]["result"]["draft"]
        self.assertEqual((latest["id"], latest["version"], latest["quantity"]), (original["id"], 2, 3))
        self.assertEqual(self.tickets(), [])
        with self.assertRaises(Problem) as error:
            self.assistant.draft_action("confirm", original, self.token)
        self.assertEqual(error.exception.status, 409)
        with ThreadPoolExecutor(2) as pool:
            receipts = list(pool.map(lambda _: self.assistant.draft_action("confirm", latest, self.token), range(2)))
        self.assertEqual(receipts[0], receipts[1])
        self.assertEqual(len(self.tickets()), 1)

    def test_unique_point_runs_route_in_same_turn(self):
        self.query.side_effect = [{"summary": "地点", "places": PLACES[:1]}, {"summary": "驾车 9 分钟"}]
        tasks = self.chat("推荐附近景点，查从酒店开车多久，再送两条毛巾和一瓶水")["tasks"]
        self.assertEqual([t["intent"] for t in tasks], ["places", "route", "room"])
        self.assertEqual(tasks[1]["result"]["message"], "驾车 9 分钟")
        self.assertEqual(self.query.call_args.args[1]["coordinates"], PLACES[0]["coordinates"])
        self.assertEqual(self.query.call_count, 2)
        draft = tasks[2]["result"]["draft"]
        self.assertEqual(draft["items"], [{"service": "towels", "quantity": 2}, {"service": "water", "quantity": 1}])
        with self.assertRaises(Problem):
            self.assistant.draft_action("revise", {**draft, "items": [draft["items"][0]]*2}, self.token)
        receipt = self.assistant.draft_action("confirm", draft, self.token)
        self.assertEqual(receipt["items"], draft["items"])
        self.assertEqual(self.tickets(), [receipt])

    def test_service_followups(self):
        self.assertEqual(self.chat("请送水")["missing"], ["water"])
        draft = self.chat("两瓶")["draft"]
        self.assertEqual(draft["quantity"], 2)
        self.assertEqual(self.chat("加一瓶")["draft"]["quantity"], 3)
        self.assertEqual(self.chat("改成一瓶")["draft"]["quantity"], 1)
        self.assertEqual(self.chat("送两条毛巾")["draft"]["items"][1]["quantity"], 2)
        self.assertEqual(self.chat("毛巾换成拖鞋")["draft"]["items"][1]["service"], "slippers")
        self.assertEqual(self.chat("不要水了")["draft"]["service"], "slippers")
        self.assertEqual(self.chat("加十双")["kind"], "clarify")
        self.assertEqual(self.chat("取消草稿")["kind"], "message")
        self.assertEqual(self.tickets(), [])

    def test_draft_quantity_changes_and_inquiries_do_not_submit(self):
        draft = self.chat("水和拖鞋各两份")["draft"]
        self.assertEqual(draft["items"], [{"service": "water", "quantity": 2},
                                          {"service": "slippers", "quantity": 2}])
        self.assertEqual(self.chat("再送一瓶水")["draft"]["quantity"], 3)
        self.assertNotIn("draft", self.chat("再送水要另外付费吗"))
        self.assertEqual(self.chat("催一下刚才的水")["target"], "requests")
        latest = self.chat("把水从三瓶改成一瓶")["draft"]
        self.assertEqual((latest["id"], latest["version"], latest["quantity"]), (draft["id"], 3, 1))
        self.assertEqual(latest["items"][1]["quantity"], 2)
        self.assertEqual(self.tickets(), [])

    def test_cleaning_and_additional_towels_share_one_draft(self):
        first = self.chat("房间保洁一下，能不能再拿两条干净的浴巾")["draft"]
        self.assertEqual(first["items"], [{"service": "cleaning", "quantity": 1},
                                          {"service": "towels", "quantity": 2}])
        latest = self.chat("再帮我送一条浴巾")["draft"]
        self.assertEqual(latest["items"][1]["quantity"], 3)
        self.assertEqual(latest["id"], first["id"])
        self.assertEqual(self.tickets(), [])

    def test_same_booking_different_session_and_expiry(self):
        self.query.return_value = {"summary": "地点", "places": PLACES}
        draft = self.chat("送两条毛巾")["draft"]
        self.chat("找附近景点")
        original = self.token
        self.token = self.store.exchange("demo")
        with self.assertRaises(Problem):
            self.assistant.draft_action("confirm", draft, self.token)
        self.assertEqual(self.chat("第二个")["kind"], "clarify")
        self.token = original
        self.assertEqual(self.chat("第九个")["kind"], "clarify")
        with self.store.connection(write=True) as db:
            db.execute("UPDATE assistant_choices SET expires_at=0")
        self.assertEqual(self.chat("第二个")["kind"], "clarify")
        self.query.assert_called_once()

    def test_guest_restrictions_and_failures(self):
        self.token = None
        tasks = self.chat("打开服务进度，再送两瓶水，去栈桥怎么走，早餐几点")["tasks"]
        self.assertEqual([t["status"] for t in tasks], ["restricted"]*3 + ["done"])
        self.query.assert_not_called()
        self.assertEqual(self.tickets(), [])

    def test_reject_invalid_model_dependencies_and_writes(self):
        with self.assertRaises(ValueError):
            Plan.model_validate({"tasks": [{"kind": "route", "text": "路线", "after": 0}]})
        message = "想出去转转"
        responses = [Mock(), Mock()]
        for response, kind in zip(responses, ("confirm", "places")):
            response.json.return_value = {"choices": [{"message": {"content": json.dumps(
                {"tasks": [{"kind": kind, "text": message}]})}}]}
        settings = {f"HOTEL_{model}_{option}": "test" for model in ("QWEN", "DEEPSEEK") for option in ("URL", "MODEL")}
        with patch.dict("os.environ", settings), patch("assistant.planner.httpx.post", side_effect=responses) as call:
            self.assertEqual(plan_message("今天天气").tasks[0].kind, "weather")
            call.assert_not_called()
            self.assertEqual(plan_message(message).tasks[0].kind, "places")
            self.assertEqual(call.call_count, 2)


    def test_confirm_words_cannot_create_order_and_room_number_is_not_quantity(self):
        self.assertEqual(self.chat("帮我送水到305房")["missing"], ["water"])
        self.assertEqual(self.chat("两瓶")["draft"]["quantity"], 2)
        self.assertEqual(self.chat("确认提交")["kind"], "clarify")
        self.assertEqual(self.tickets(), [])

    def test_ordinal_landmark_and_route_label(self):
        self.query.return_value = {"summary": "测试"}
        self.chat("去第一海水浴场怎么走")
        self.assertEqual(self.query.call_args.args[1], "第一海水浴场")
        self.query.return_value = {"summary": "地点", "places": PLACES}
        self.chat("推荐附近景点")
        self.query.return_value = {"summary": "从五四广场到终点，驾车约 8 分钟。",
                                   "map": {"route": {"duration_s": 480}, "markers": [{"id": "end", "label": "终点"}]}}
        result = self.chat("去第二个景点开车多久")
        self.assertEqual(self.query.call_count, 3)
        self.assertEqual(self.query.call_args.kwargs["mode"], "driving")
        self.assertIn("小青岛", result["message"])
        self.assertEqual(result["map"]["markers"][0]["label"], "小青岛")
