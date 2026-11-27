"""Integration checks for permissions, booking lifecycle and the work queue."""

import http.cookiejar
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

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


if __name__ == "__main__":
    unittest.main()
