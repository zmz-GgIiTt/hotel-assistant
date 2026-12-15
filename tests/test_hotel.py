"""Integration checks for permissions, booking lifecycle and the work queue."""

import http.cookiejar
import importlib.util
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from unittest.mock import Mock, patch

from PIL import Image, PngImagePlugin

from assistant.amap import AMapClient, AMapError
from assistant.vision import VisionHints
from assistant.graph_store import GraphStoreError
from backend.app import HotelServer


class HotelTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "hotel.sqlite3"
        self.server = HotelServer(("127.0.0.1", 0), self.db, "test-secret")
        self.addCleanup(self.server.server_close)
        worker = threading.Thread(target=self.server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.client = self.browser()

    def browser(self):
        return build_opener(ProxyHandler({}), HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, path, body=None, admin=False, status=200, client=None):
        headers = {"Authorization": "Bearer test-secret"} if admin else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        payload = None if body is None else json.dumps(body).encode()
        req = Request(self.url + path, payload, headers)
        try:
            response = (client or self.client).open(req, timeout=4)
        except HTTPError as caught:
            response = caught
        with response:
            self.assertEqual(response.code, status, path)
            raw = response.read()
            if response.headers.get_content_type() == "application/json":
                return json.loads(raw)
            return raw

    def check_in(self, room="305", client=None):
        stay = self.request("/api/admin/stays", {
            "room": room, "booking_ref": "booking-" + room, "hours": 24,
        }, admin=True, status=201)
        code = stay["entry"].split("=")[1]
        self.assertEqual(self.request("/api/session", {"code": code}, client=client)["role"], "guest")
        return stay, code

    def test_desk_and_expired_room(self):
        self.assertIn(b"app.js", self.request("/"))
        self.assertEqual(self.request("/api/session")["role"], "visitor")
        self.request("/api/feedback", {"content": "test"}, status=403)
        stay, code = self.check_in()
        self.assertEqual(self.request("/api/session")["room"], "305")
        with self.server.store.connection(write=True) as db:
            db.execute("UPDATE stays SET expires_at = 0 WHERE id = ?", (stay["id"],))
        self.assertEqual(self.request("/api/session")["role"], "visitor")
        self.assertEqual(self.request("/api/session", {"code": code})["role"], "visitor")
        self.request("/api/requests", status=403)

    def test_request_queue_and_booking_isolation(self):
        self.request("/api/admin/overview", status=401)
        stay, code = self.check_in()
        request = {"service": "towels", "quantity": 2, "note": "", "key": "repeat"}
        first = self.request("/api/requests", request, status=201)
        repeat = self.request("/api/requests", request, status=201)
        self.assertEqual(first["id"], repeat["id"])
        self.request("/api/feedback", {"content": "测试反馈"}, status=201)
        admin = self.request("/api/admin/overview", admin=True)
        self.assertEqual(len(admin["requests"]), 1)
        self.assertEqual(admin["feedback"][0]["content"], "测试反馈")
        self.request("/api/admin/requests/advance", {"id": first["id"], "stage": 2}, admin=True, status=409)
        for stage in range(1, 4):
            self.request("/api/admin/requests/advance", {"id": first["id"], "stage": stage, "team": "客房部"}, admin=True)
        self.assertEqual([step["stage"] for step in self.request("/api/requests")[0]["nodes"]], [0, 1, 2, 3])
        self.request("/api/admin/stays/end", {"id": stay["id"]}, admin=True)
        self.assertEqual(self.request("/api/session")["role"], "visitor")
        self.assertEqual(self.request("/api/session", {"code": code})["role"], "visitor")
        self.check_in()
        self.assertEqual(self.request("/api/requests"), [])

    @unittest.skipUnless(importlib.util.find_spec("qrcode"), "qrcode is not installed")
    def test_staff_can_render_both_qr_codes(self):
        stay, _ = self.check_in()
        for entry in ("/#desk", stay["entry"]):
            qr = self.request("/api/admin/qr", {"url": self.url + entry}, admin=True)
            self.assertIn(b"<svg", qr)
            self.assertIn(b"<path", qr)

    def test_assistant_draft_requires_confirmation_of_current_version(self):
        message = {"message": "能送两条毛巾吗？"}
        self.assertEqual(self.request("/api/assistant/chat", message)["kind"], "restricted")
        stay, _ = self.check_in()
        draft = self.request("/api/assistant/chat", message)["draft"]
        self.assertEqual((draft["room"], draft["quantity"]), ("305", 2))
        self.assertEqual(self.request("/api/requests"), [])
        original = {"id": draft["id"], "version": draft["version"]}
        revised = self.request("/api/assistant/drafts/revise", {
            **original, "service": "towels", "quantity": 3, "note": "谢谢",
        })["draft"]
        self.request("/api/assistant/drafts/confirm", original, status=409)
        control = {"id": revised["id"], "version": revised["version"]}
        someone_else = self.browser()
        self.check_in("306", someone_else)
        self.request("/api/assistant/drafts/confirm", control, status=404, client=someone_else)
        result = self.request("/api/assistant/drafts/confirm", control)
        repeat = self.request("/api/assistant/drafts/confirm", control)
        self.assertEqual((result["id"], result["quantity"], result["source"]), (repeat["id"], 3, "assistant"))
        self.assertEqual(len(self.request("/api/requests")), 1)

        next_draft = self.request("/api/assistant/chat", message)["draft"]
        canceled = {"id": next_draft["id"], "version": next_draft["version"]}
        self.request("/api/assistant/drafts/cancel", canceled)
        self.request("/api/assistant/drafts/confirm", canceled, status=409)
        last = self.request("/api/assistant/chat", message)["draft"]
        self.request("/api/admin/stays/end", {"id": stay["id"]}, admin=True)
        self.request("/api/assistant/drafts/confirm", {"id": last["id"], "version": last["version"]}, status=403)

    def test_agent_rejects_unknown_tool_and_conflicting_inputs(self):
        assistant = self.server.assistant
        with patch.object(assistant.travel, "query") as travel, patch.object(assistant.vision, "inspect") as inspect:
            self.request("/api/assistant/chat", {"message": "查询", "travel": {"kind": "draft"}}, status=400)
            self.request("/api/assistant/chat", {
                "message": "查询", "attachment_ids": ["a" * 24], "travel": {"kind": "weather"},
            }, status=400)
            travel.assert_not_called()
            inspect.assert_not_called()

    def test_hotel_answers_and_manual_review(self):
        question = {"message": "请问早餐几点开始？"}
        item = {"title": "酒店早餐", "keywords": "早餐 早饭 餐厅", "content": "早餐从 07:00 开始。", "visibility": "public"}
        self.assertEqual(self.request("/api/assistant/chat", question)["kind"], "unanswered")
        self.assertEqual(self.request("/api/assistant/chat", question)["kind"], "unanswered")
        published = self.request("/api/admin/assistant/articles", item, admin=True)
        first = self.request("/api/assistant/chat", question)
        self.assertEqual(first["message"], item["content"])
        self.assertIsNone(first["reply_id"])
        self.request("/api/assistant/report", {"reply_id": "unknown"}, status=403)
        self.check_in()
        result = self.request("/api/assistant/chat", question)
        self.request("/api/assistant/report", {"reply_id": result["reply_id"], "comment": "营业时间变了"})
        review = self.request("/api/admin/assistant", admin=True)["reviews"]
        self.assertEqual({(entry["reason"], entry["occurrences"]) for entry in review}, {("unanswered", 2), ("incorrect", 1)})
        self.request("/api/admin/assistant/articles", {**item, "id": published["id"], "content": "早餐从 06:30 开始。"}, admin=True)
        self.request("/api/admin/assistant/reviews", {"id": review[0]["id"], "resolution": "updated"}, admin=True)
        new = self.request("/api/assistant/chat", question)
        self.assertIn("06:30", new["message"])
        self.assertEqual(new["sources"][0]["title"], "酒店早餐")

    def test_graph_answer_contract_and_sqlite_fallback(self):
        answerer = Mock()
        self.server.assistant.graph_answer = answerer
        answerer.answer.return_value = ("早餐在一层。", [{
            "chunk_id": "f:1:1", "title": "餐厅楼层", "document_id": "f", "document": "设施导览",
            "version": 1, "updated_at": 1795741200,
        }])
        message = {"message": "早餐在哪层？"}
        response = self.request("/api/assistant/chat", message)
        self.assertEqual(response["kind"], "answer")
        self.assertEqual(response["sources"][0]["chunk_id"], "f:1:1")
        answerer.answer.assert_called_with(
            message["message"], resident=False, scope={"publication_keys": [], "replaced_documents": []},
        )
        self.check_in()
        response = self.request("/api/assistant/chat", message)
        answerer.answer.assert_called_with(
            message["message"], resident=True, scope={"publication_keys": [], "replaced_documents": []},
        )
        self.request("/api/assistant/report", {"reply_id": response["reply_id"]})
        local_article = {"title": "早餐厅", "keywords": "早餐", "content": "餐厅在二层。", "visibility": "public"}
        self.request("/api/admin/assistant/articles", local_article, admin=True)
        answerer.answer.return_value = "", []
        self.assertEqual(self.request("/api/assistant/chat", message)["kind"], "unanswered")
        answerer.answer.side_effect = GraphStoreError("fixture")
        self.assertEqual(self.request("/api/assistant/chat", message)["message"], local_article["content"])

    def test_publication_keeps_live_version_and_retries_the_failed_edit(self):
        publisher = self.server.assistant.publisher
        publisher.graph = Mock()
        base = {"title": "早餐", "keywords": "早餐", "content": "早餐从 07:00 开始。", "visibility": "public"}
        article_id = self.request("/api/admin/assistant/articles", base, admin=True)["id"]

        def article():
            return self.request("/api/admin/assistant", admin=True)["articles"][0]

        message = {"message": "早餐几点开始？"}
        self.assertEqual(article()["publication_status"], "pending")
        self.assertEqual(self.request("/api/assistant/chat", message)["kind"], "unanswered")
        self.assertTrue(publisher.publish_next())
        self.assertEqual(article()["published_version"], 1)
        self.assertEqual(self.request("/api/assistant/chat", message)["message"], base["content"])

        revision = {**base, "id": article_id, "content": "早餐从 06:30 开始。"}
        self.request("/api/admin/assistant/articles", revision, admin=True)
        publisher.graph.stage_publication.side_effect = GraphStoreError("索引暂不可用")
        self.assertTrue(publisher.publish_next())
        self.assertEqual(article()["publication_status"], "failed")
        self.assertEqual(article()["index_error"], "索引暂不可用")
        self.assertEqual(article()["published_version"], 1)
        self.assertEqual(self.request("/api/assistant/chat", message)["message"], base["content"])

        self.request("/api/admin/assistant/articles/retry", {"id": article_id}, admin=True)
        publisher.graph.stage_publication.side_effect = None
        self.assertTrue(publisher.publish_next())
        self.assertEqual(article()["published_version"], 2)
        self.assertEqual(self.request("/api/assistant/chat", message)["message"], revision["content"])
        self.request("/api/admin/assistant/articles/withdraw", {"id": article_id}, admin=True)
        self.assertEqual(article()["publication_status"], "withdrawn")
        self.assertEqual(self.request("/api/assistant/chat", message)["kind"], "unanswered")

    def test_older_index_job_cannot_publish_or_reopen_old_public_scope(self):
        assistant = self.server.assistant
        publisher = assistant.publisher
        publisher.graph = Mock()
        base = {"title": "泳池", "keywords": "泳池", "content": "泳池在一层。", "visibility": "public"}
        article_id = assistant.update_article(base)
        self.assertTrue(publisher.publish_next())
        self.assertTrue(publisher.scope(False)["publication_keys"])
        assistant.update_article({**base, "id": article_id, "visibility": "guest"})
        old_job = publisher.claim()
        self.assertEqual(old_job["version"], 2)
        self.assertEqual(publisher.scope(False)["publication_keys"], [])
        assistant.update_article({**base, "id": article_id, "content": "泳池在二层。"})
        self.assertEqual(publisher.scope(False)["publication_keys"], [])
        self.assertTrue(publisher.publish_next())
        self.assertFalse(publisher.finish(old_job))
        self.assertEqual(publisher.scope(False)["publication_keys"], [f"{publisher.document_id(article_id)}:3"])

    def test_guest_place_lookup_and_cached_place_contract(self):
        provider = self.server.assistant.travel
        provider.city = "青岛市"
        provider.amap = AMapClient("fixture-key")
        message = {"message": "找五四广场附近的美食"}
        with patch.object(provider.amap, "get") as get:
            reply = self.request("/api/assistant/chat", message)
            self.assertEqual(reply["kind"], "restricted")
            get.assert_not_called()

            self.check_in()
            get.side_effect = [
                {"pois": [{"id": "B1", "name": "五四广场", "cityname": "青岛市", "location": "120.34,36.06"}]},
                {"pois": [{"id": "B2", "name": "示例小吃", "cityname": "青岛市", "location": "120.33,36.05"}]},
            ]
            reply = self.request("/api/assistant/chat", message)
            self.assertEqual(reply["kind"], "travel")
            self.assertEqual(reply["places"][0]["id"], "B2")
            self.assertEqual(reply["map"]["coord_system"], "GCJ-02")
            structured = {**message, "travel": {"kind": "places", "keyword": "美食", "near": "五四广场"}}
            self.assertEqual(self.request("/api/assistant/chat", structured), reply)
            self.assertEqual(get.call_count, 2)

    def test_travel_candidates_carry_the_original_normalized_request(self):
        self.check_in()
        provider = self.server.assistant.travel
        cases = [
            (
                {"message": "五四广场附近有什么美食？"}, "near",
                {"kind": "places", "near": "五四广场", "keyword": "美食", "category": "food"},
            ),
            (
                {"message": "从五四广场到栈桥的驾车路线"}, "origin",
                {"kind": "route", "origin": "五四广场", "destination": "栈桥", "mode": "driving"},
            ),
            (
                {"message": "五四广场附近路况", "travel": {"kind": "traffic", "near": "五四广场"}}, "near",
                {"kind": "traffic", "near": "五四广场"},
            ),
        ]
        for original, field, expected in cases:
            candidate = {
                "kind": "clarify", "message": "请选择地标", "select_field": field,
                "places": [{"id": "B1", "name": "五四广场"}],
            }
            with self.subTest(expected=expected), patch.object(provider, "query", return_value=candidate):
                response = self.request("/api/assistant/chat", original)
                self.assertEqual(response["select_field"], field)
                self.assertEqual(response["travel_request"], expected)

    def test_amap_cache_separates_modes_and_never_requests_crowd(self):
        provider = self.server.assistant.travel
        provider.city = "青岛市"
        provider.amap = AMapClient("fixture-key")
        route = {"kind": "route", "origin": "五四广场", "destination": "栈桥"}
        result = {"summary": "测试路线", "source": "Fixture", "observed_at": "2026-11-27T12:00:00+08:00"}

        def ask(travel):
            return self.request("/api/assistant/chat", {"message": "测试", "travel": travel})

        with patch.object(provider.amap, "query_route", return_value=result) as query, patch.object(provider, "fetch") as fetch:
            self.assertEqual(ask(route)["kind"], "restricted")
            self.assertEqual(ask({"kind": "crowd"})["kind"], "message")
            self.check_in()
            self.assertEqual(ask({"kind": "crowd", "destination": "五四广场"})["kind"], "message")
            fetch.assert_not_called()
            query.assert_not_called()

        with patch.object(provider.amap, "query_route", return_value=result) as query:
            with patch("assistant.travel.monotonic", return_value=100):
                self.assertFalse(ask(route)["travel"]["stale"])
                self.assertFalse(ask(route)["travel"]["stale"])
                ask({**route, "mode": "driving"})
                self.assertEqual([call.args[-1] for call in query.call_args_list], ["walking", "driving"])
            with patch("assistant.travel.monotonic", return_value=450):
                query.side_effect = AMapError("10016")
                self.assertTrue(ask(route)["travel"]["stale"])

        invalid = {**route, "origin": {"coord_system": "WGS84", "coordinates": [True, 36.06]}}
        self.request("/api/assistant/chat", {"message": "测试", "travel": invalid}, status=400)

    def test_image_upload_and_vision_use_are_session_bound(self):
        raw = BytesIO()
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("comment", "private metadata fixture")
        Image.new("RGB", (48, 48), "white").save(raw, format="PNG", pnginfo=metadata)

        def upload(content, mime="image/png", status=201, complete=True):
            headers = b'--image-fixture\r\nContent-Disposition: form-data; name="file"; filename="sample.png"\r\n'
            body = headers + f"Content-Type: {mime}\r\n\r\n".encode() + content
            if complete:
                body += b"\r\n--image-fixture--\r\n"
            request = Request(self.url + "/api/assistant/attachments", body, {
                "Content-Type": "multipart/form-data; boundary=image-fixture",
            })
            try:
                response = self.client.open(request, timeout=4)
            except HTTPError as error:
                response = error
            with response:
                self.assertEqual(response.code, status)
                return json.load(response)

        upload(raw.getvalue(), status=403)
        stay, code = self.check_in()
        upload(b"plain text pretending to be a photo", status=415)
        upload(raw.getvalue(), mime="image/jpeg", status=415)
        upload(raw.getvalue(), status=400, complete=False)
        upload(b"x" * (5 * 1024 * 1024 + 1), status=413)
        attachment = upload(raw.getvalue())
        self.assertEqual(attachment["mime_type"], "image/jpeg")
        media = self.server.assistant.media
        path = media.directory / (attachment["id"] + ".jpg")
        with Image.open(path) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertFalse(image.getexif())
            self.assertNotIn("comment", image.info)

        message = {"attachment_ids": [attachment["id"]]}
        other = self.browser()
        self.request("/api/session", {"code": code}, client=other)
        with patch.object(self.server.assistant.vision, "inspect", return_value=VisionHints(category="unknown")) as inspect:
            self.request("/api/assistant/chat", message, status=404, client=other)
            inspect.assert_not_called()
            self.assertEqual(self.request("/api/assistant/chat", message)["kind"], "clarify")
            inspect.assert_called_once()
        with self.server.store.connection(write=True) as db:
            db.execute("UPDATE assistant_attachments SET expires_at = 0 WHERE id = ?", (attachment["id"],))
        self.request("/api/assistant/chat", message, status=404)
        media.cleanup()
        self.assertFalse(path.exists())
        self.request("/api/admin/stays/end", {"id": stay["id"]}, admin=True)
        self.request("/api/assistant/chat", message, status=403)

    def test_travel_permissions_and_adaptive_cache(self):
        provider = self.server.assistant.travel
        self.assertEqual(self.request("/api/assistant/chat", {"message": "去博物馆怎么走？"})["kind"], "restricted")
        calls = []

        class TravelFixture(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append(parse_qs(urlsplit(self.path).query))
                body = json.dumps({
                    "summary": "Fixture weather", "source": "Fixture source", "observed_at": "2026-11-27T12:00:00+08:00",
                }).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), TravelFixture)
        self.addCleanup(upstream.server_close)
        worker = threading.Thread(target=upstream.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(upstream.shutdown)
        provider.url = f"http://127.0.0.1:{upstream.server_port}/data"
        provider.city = "测试城市"
        provider.origin = "酒店"
        policy = {"threshold": 1, "high_seconds": 30, "low_seconds": 180}
        saved = self.request("/api/admin/assistant/travel-policy", policy, admin=True)
        self.assertEqual(saved["ttl_seconds"], 180)
        with patch("assistant.travel.monotonic", return_value=100):
            first = self.request("/api/assistant/chat", {"message": "天气如何？"})
            self.assertEqual(first["travel"]["source"], "Fixture source")
        with patch("assistant.travel.monotonic", return_value=155):
            self.request("/api/assistant/chat", {"message": "天气如何？"})
            self.assertEqual(len(calls), 1)
            self.check_in()
            self.request("/api/assistant/chat", {"message": "天气如何？"})
            self.assertEqual(len(calls), 2)
            self.request("/api/assistant/chat", {"message": "从酒店到博物馆怎么走？"})
            self.assertEqual(calls[-1]["kind"], ["route"])
            self.assertEqual(calls[-1]["destination"], ["博物馆"])

    def test_site_settings_are_public_but_secrets_stay_server_side(self):
        settings = {
            "HOTEL_AMAP_JS_KEY": "js-public-key",
            "HOTEL_AMAP_JS_PROXY_URL": "https://hotel.example.com/_AMapService",
            "HOTEL_AMAP_JS_SECURITY_CODE": "security-code-must-stay",
            "HOTEL_AMAP_WEB_KEY": "web-service-secret",
            "HOTEL_CITY": "青岛市",
        }
        with patch.dict(os.environ, settings):
            site = self.request("/api/site")
            with self.client.open(self.url + "/", timeout=4) as page:
                csp = page.headers.get("Content-Security-Policy", "")
        self.assertEqual(site["amap_js_key"], "js-public-key")
        self.assertEqual(site["amap_js_proxy_url"], settings["HOTEL_AMAP_JS_PROXY_URL"])
        self.assertEqual(site["city"], "青岛市")
        self.assertEqual(site["upload"], {
            "max_bytes": 5 * 1024 * 1024, "max_active": 8,
            "max_per_message": 3, "ttl_seconds": 900,
        })
        serialized = json.dumps(site)
        self.assertNotIn(settings["HOTEL_AMAP_JS_SECURITY_CODE"], serialized)
        self.assertNotIn(settings["HOTEL_AMAP_WEB_KEY"], serialized)
        for origin in ("https://*.amap.com", "https://*.autonavi.com"):
            self.assertIn(origin, csp)
        self.assertIn("'unsafe-eval'", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)


if __name__ == "__main__":
    unittest.main()
