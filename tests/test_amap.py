"""Validate AMap POI request parameters and the app-facing place contract."""

import unittest
from io import BytesIO
from unittest.mock import patch

from assistant.amap import AMapClient, AMapError


def poi(poi_id, name, city="西安市", location="108.94,34.26"):
    return {"id": poi_id, "name": name, "cityname": city, "location": location, "address": "示例地址"}


class AMapTest(unittest.TestCase):
    def setUp(self):
        self.client = AMapClient("fixture-key")

    @patch.object(AMapClient, "get")
    def test_city_search_filters_invalid_and_out_of_city_places(self, get):
        get.return_value = {"pois": [
            poi("B1", "西安钟楼"), poi("B2", "异地钟楼", "北京市"),
            poi("B3", "坏坐标", location="108.94,NaN"),
        ]}
        result = self.client.query_places("西安市", "钟楼", "", "scenic")
        get.assert_called_once_with(
            "/v5/place/text", region="西安市", city_limit="true", page_size=6,
            types="110000", keywords="钟楼",
        )
        self.assertEqual([p["id"] for p in result["places"]], ["B1"])
        self.assertEqual(result["places"][0]["coordinates"], [108.94, 34.26])
        self.assertEqual(result["map"]["coord_system"], "GCJ-02")

    @patch.object(AMapClient, "get")
    def test_ambiguous_landmark_can_be_resolved_by_place_id(self, get):
        get.side_effect = [
            {"pois": [poi("B1", "钟楼"), poi("B2", "钟楼")]},
            {"pois": [poi("B2", "钟楼")]},
            {"pois": [poi("B3", "示例小吃")]},
        ]
        choices = self.client.query_places("西安市", "美食", "钟楼", "food")
        self.assertEqual(choices["kind"], "clarify")
        self.assertEqual(choices["select_field"], "near")
        self.assertEqual([p["id"] for p in choices["places"]], ["B1", "B2"])
        result = self.client.query_places("西安市", "美食", {"place_id": "B2"}, "food")
        self.assertEqual(result["places"][0]["id"], "B3")
        self.assertEqual(get.call_args_list[1].args, ("/v5/place/detail",))
        self.assertEqual(get.call_args_list[1].kwargs, {"id": "B2"})
        self.assertEqual(get.call_args.args, ("/v5/place/around",))
        self.assertEqual(get.call_args.kwargs["location"], "108.940000,34.260000")
        self.assertEqual(get.call_args.kwargs["types"], "050000")
        self.assertNotIn("keywords", get.call_args.kwargs)

    @patch("assistant.amap.opener.open")
    def test_marks_a_platform_mismatch_with_safe_error(self, open_request):
        open_request.return_value = BytesIO(b'{"status":"0","infocode":"10009","info":"fixture-key"}')
        with self.assertRaises(AMapError) as caught:
            self.client.get("/v5/place/text", keywords="fixture")
        self.assertEqual(caught.exception.code, "10009")
        self.assertNotIn(self.client.key, str(caught.exception))
