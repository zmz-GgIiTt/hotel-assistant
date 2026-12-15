"""Validate AMap POI request parameters and the app-facing place contract."""

import unittest
from contextlib import nullcontext
import httpx
from unittest.mock import patch

from assistant.amap import AMapClient, AMapError


def poi(poi_id, name, city="青岛市", location="120.34,36.06"):
    return {"id": poi_id, "name": name, "cityname": city, "location": location, "address": "示例地址"}


class AMapTest(unittest.TestCase):
    def setUp(self):
        self.client = AMapClient("fixture-key")

    @patch.object(AMapClient, "get")
    def test_city_search_filters_invalid_and_out_of_city_places(self, get):
        get.return_value = {"pois": [
            {**poi("B1", "五四广场"), "photos": [
                {"url": "https://invalid.example/pic.jpg"},
                {"url": "http://store.is.autonavi.com/pic.jpg"},
            ]},
            poi("B2", "异地五四广场", "北京市"),
            poi("B3", "坏坐标", location="120.34,NaN"),
        ]}
        result = self.client.query_places("青岛市", "五四广场", "", "scenic")
        get.assert_called_once_with(
            "/v5/place/text", region="青岛市", city_limit="true", page_size=6,
            types="110000", keywords="五四广场", show_fields="photos",
        )
        self.assertEqual([p["id"] for p in result["places"]], ["B1"])
        self.assertEqual(result["places"][0]["coordinates"], [120.34, 36.06])
        self.assertEqual(result["map"]["coord_system"], "GCJ-02")
        self.assertEqual(result["media"][0]["place_id"], "B1")
        self.assertEqual(result["media"][0]["url"], "https://store.is.autonavi.com/pic.jpg")

    @patch.object(AMapClient, "get")
    def test_ambiguous_landmark_can_be_resolved_by_place_id(self, get):
        get.side_effect = [
            {"pois": [poi("B1", "五四广场"), poi("B2", "五四广场")]},
            {"pois": [poi("B2", "五四广场")]},
            {"pois": [poi("B3", "示例小吃")]},
        ]
        choices = self.client.query_places("青岛市", "美食", "五四广场", "food")
        self.assertEqual(choices["kind"], "clarify")
        self.assertEqual(choices["select_field"], "near")
        self.assertEqual([p["id"] for p in choices["places"]], ["B1", "B2"])
        result = self.client.query_places("青岛市", "美食", {"place_id": "B2"}, "food")
        self.assertEqual(result["places"][0]["id"], "B3")
        self.assertEqual(get.call_args_list[1].args, ("/v5/place/detail",))
        self.assertEqual(get.call_args_list[1].kwargs, {"id": "B2"})
        self.assertEqual(get.call_args.args, ("/v5/place/around",))
        self.assertEqual(get.call_args.kwargs["location"], "120.340000,36.060000")
        self.assertEqual(get.call_args.kwargs["types"], "050000")
        self.assertNotIn("keywords", get.call_args.kwargs)

    @patch("assistant.amap.httpx.stream")
    def test_marks_a_platform_mismatch_with_safe_error(self, open_request):
        open_request.return_value = nullcontext(httpx.Response(
            200, json={"status": "0", "infocode": "10009", "info": "fixture-key"},
            request=httpx.Request("GET", "https://example.org")))
        with self.assertRaises(AMapError) as caught:
            self.client.get("/v5/place/text", keywords="fixture")
        self.assertEqual(caught.exception.code, "10009")
        self.assertNotIn(self.client.key, str(caught.exception))

    @patch.object(AMapClient, "get")
    def test_route_builds_gcj02_polyline_with_one_gps_conversion(self, get):
        get.side_effect = [
            {"locations": "120.34,36.06"},
            {"pois": [poi("B2", "栈桥", location="120.32,36.04")]},
            {"route": {"paths": [{"distance": "200", "cost": {"duration": "120"}, "steps": [
                {"instruction": "直行", "step_distance": "80", "polyline": "120.34,36.06;120.33,36.05"},
                {"instruction": "左转", "step_distance": "120", "polyline": "120.33,36.05;120.32,36.04"},
            ]}]}},
        ]
        origin = {"coord_system": "WGS84", "coordinates": [120.35, 36.05]}
        result = self.client.query_route("青岛市", origin, {"place_id": "B2"}, "walking")
        self.assertEqual(get.call_args_list[0].args, ("/v3/assistant/coordinate/convert",))
        self.assertEqual(get.call_args_list[0].kwargs["coordsys"], "gps")
        self.assertEqual(get.call_args.args, ("/v5/direction/walking",))
        self.assertEqual(get.call_args.kwargs["origin"], "120.340000,36.060000")
        route = result["map"]["route"]
        self.assertEqual(route["polyline"], [[120.34, 36.06], [120.33, 36.05], [120.32, 36.04]])
        self.assertEqual(route["distance_m"], 200)
        self.assertEqual(route["duration_s"], 120)

    @patch.object(AMapClient, "get")
    def test_city_level_geocode_prompts_for_a_precise_origin(self, get):
        get.side_effect = [
            {"pois": []},
            {"geocodes": [{"city": "青岛市", "level": "市", "location": "120.3,36.1"}]},
        ]
        result = self.client.query_route("青岛市", "未知酒店", "栈桥", "driving")
        self.assertEqual(result["kind"], "clarify")
        self.assertEqual(result["select_field"], "origin")
        self.assertEqual(get.call_count, 2)

    @patch.object(AMapClient, "get")
    def test_weather_uses_city_code_and_provider_report_time(self, get):
        stamp = "2026-11-27 09:41:00"
        get.side_effect = [
            {"districts": [{"name": "青岛市", "adcode": "370200", "level": "city"}]},
            {"lives": [{"reporttime": stamp, "temperature": "8", "weather": "晴"}]},
            {"forecasts": [{"reporttime": stamp, "casts": [
                {"date": "2026-11-28", "dayweather": "多云", "nightweather": "晴", "daytemp": "11", "nighttemp": "0"},
            ]}]},
        ]
        current = self.client.query_weather("青岛市", forecast=False)
        future = self.client.query_weather("青岛市", forecast=True)
        self.assertEqual(current["observed_at"], "2026-11-27T09:41:00+08:00")
        self.assertEqual(current["weather"]["temperature_c"], 8)
        self.assertEqual(future["weather"]["days"][0]["night_temperature_c"], 0)
        self.assertEqual(get.call_args.kwargs, {"city": "370200", "extensions": "all"})
        self.assertEqual(get.call_count, 3)
