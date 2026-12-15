import json
import tempfile
import time
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from redis import RedisError

from assistant.amap import AMapClient, AMapError
from assistant.travel import TravelProvider
from backend.app import HotelApp, DEMO_CODE
from backend.asgi import create_app


class ApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_phone_flow(self):
        with tempfile.TemporaryDirectory() as root:
            hotel = HotelApp(Path(root) / "demo.sqlite3", "test", demo=True)
            transport = httpx.ASGITransport(app=create_app(hotel))
            async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
                self.assertIn("app.js", (await client.get("/")).text)
                self.assertEqual((await client.get("/api/admin/overview")).status_code, 401)
                bad = await client.post("/api/assistant/chat", content=b"a"*16385)
                self.assertEqual(bad.status_code, 413)
                login = await client.post("/api/session", json={"code": DEMO_CODE})
                self.assertIn("HttpOnly", login.headers["set-cookie"])
                result = await client.post("/api/assistant/chat", json={"message": "早餐几点，送两瓶水"})
                self.assertEqual(result.status_code, 200)
                draft = result.json()["tasks"][1]["result"]["draft"]
                self.assertEqual((await client.get("/api/requests")).json(), [])
                receipt = await client.post("/api/assistant/drafts/confirm", json=draft)
                self.assertEqual(receipt.json()["quantity"], 2)
                overview = await client.get("/api/admin/overview", headers={"Authorization": "Bearer test"})
                self.assertEqual(overview.json()["requests"][0]["items"], draft["items"])


class TransportTest(unittest.TestCase):
    @patch("assistant.amap.httpx.stream")
    def test_retry_only_temporary_failure(self, stream):
        request = httpx.Request("GET", "https://example.org")
        stream.side_effect = [httpx.ConnectTimeout("offline"),
                              nullcontext(httpx.Response(200, request=request, json={"status": "1"}))]
        self.assertEqual(AMapClient("fixture").get("/test"), {"status": "1"})
        self.assertEqual(stream.call_count, 2)
        stream.side_effect = [nullcontext(httpx.Response(403, request=request))]
        with self.assertRaises(AMapError):
            AMapClient("fixture").get("/test")
        self.assertEqual(stream.call_count, 3)

    def test_redis_hit_failure_and_location_exclusion(self):
        provider = TravelProvider()
        provider.amap = AMapClient("fixture")
        provider.city = "青岛市"
        provider.redis = Mock()
        provider.redis.get.return_value = json.dumps({"summary": "晴", "_stored_at": time.time()})
        provider.fetch = Mock(return_value={"summary": "新结果"})
        self.assertEqual(provider.query("weather", "", "", 1800)["summary"], "晴")
        provider.fetch.assert_not_called()
        provider.query("places", "美食", {"coordinates": [120.3, 36.1]}, 300)
        provider.redis.get.assert_called_once()
        provider.redis.get.side_effect = RedisError()
        self.assertEqual(provider.query("traffic", "香港中路", "", 300)["summary"], "新结果")

    def test_expired_route_not_used_indefinitely(self):
        provider = TravelProvider()
        provider.city = "青岛市"
        provider.amap = AMapClient("fixture")
        provider.fetch = Mock(side_effect=[{"summary": "上次路线"}, AMapError()])
        with patch("assistant.travel.monotonic", return_value=100):
            provider.query("route", "栈桥", "五四广场", 1800)
        with patch("assistant.travel.monotonic", return_value=3000):
            self.assertNotIn("summary", provider.query("route", "栈桥", "五四广场", 1800))
