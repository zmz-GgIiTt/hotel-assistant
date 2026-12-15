"""Unit tests for assistant routing without database or network calls."""

import unittest

from assistant.agent import Intent, route_intent


class AgentRoutingTest(unittest.TestCase):
    def test_navigation_and_hotel_question(self):
        self.assertEqual(route_intent("我要投诉"), Intent("navigate", "feedback"))
        self.assertEqual(route_intent("怎么查服务进度"), Intent("navigate", "requests"))
        self.assertEqual(route_intent("怎么叫服务"), Intent("navigate", "request"))
        self.assertEqual(route_intent("酒店早餐几点开始"), Intent("hotel"))

    def test_service_and_travel_parameters(self):
        draft = route_intent("可以送两条浴巾吗")
        self.assertEqual(draft, Intent("draft", fields={"service": "towels", "quantity": 2, "note": ""}))
        self.assertEqual(route_intent("天气怎么样"), Intent("travel", "weather"))
        self.assertEqual(
            route_intent("从大堂到博物馆怎么走？"),
            Intent("travel", "route", {"origin": "大堂", "destination": "博物馆"}),
        )

    def test_nearby_food_question_routes_to_place_search(self):
        self.assertEqual(
            route_intent("五四广场附近有什么美食？"),
            Intent("travel", "places", {"near": "五四广场", "keyword": "美食", "category": "food"}),
        )
        self.assertEqual(route_intent("酒店附近有哪些客房设施？"), Intent("hotel"))
