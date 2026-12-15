"""Reproducible synthetic checks. Live mode counts actual AMap calls separately."""

import argparse
from collections import Counter
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
from time import sleep

from assistant.planner import plan_message, rules
from assistant.room import update_items
from backend.config import load_local_config


@dataclass(frozen=True)
class Case:
    message: str
    intents: tuple[str, ...]
    items: tuple = ()
    dependency: tuple | None = None


def trips():
    for landmark in ("五四广场", "栈桥", "八大关"):
        yield f"{landmark}附近有哪些美食", "places"
        yield f"{landmark}附近有什么景点", "places"
    for landmark in ("栈桥", "八大关", "小青岛公园", "青岛站", "青岛海底世界", "青岛奥帆中心"):
        for mode in ("步行", "驾车"):
            yield f"从五四广场到{landmark}的{mode}路线", "route"
    for road in ("香港中路", "东海西路", "山东路", "南京路"):
        yield f"{road}现在路况", "traffic"
    yield "今天的天气", "weather"
    yield "明天会下雨吗", "weather"


def cases():
    for phrase, kind in trips():
        for prefix in ("", "请问", "帮我查一下", "查查", "看看"):
            yield Case(prefix+phrase, (kind,))
    for prefix in ("", "请问", "我想知道", "麻烦告诉我", "能告诉我"):
        for topic in ("早餐在哪里", "几时退房", "怎么寄存行李", "WiFi怎么连", "停车免费吗", "健身房几点开门"):
            yield Case(prefix+topic, ("hotel",))
    for qty, number in enumerate(("一", "两", "三", "四", "五"), start=1):
        for item, noun in (("water", "瓶水"), ("slippers", "双拖鞋"), ("towels", "条毛巾")):
            service = number + noun
            expected = ((item, qty),)
            yield Case("麻烦送" + service, ("room",), expected)
            yield Case("我需要" + service, ("room",), expected)
            yield Case("打开服务进度，再送" + service, ("requests", "room"), expected)
            yield Case("早餐几点，明天天气如何，给我" + service, ("hotel", "weather", "room"), expected)
            yield Case("推荐附近景点，打车要多久，再送" + service, ("places", "route", "room"), expected, (1, 0))
            extra = ("water", 1) if item != "water" else ("towels", 1)
            second = "一瓶水" if item != "water" else "一条毛巾"
            yield Case("去栈桥开车多久，送"+service+"和"+second, ("route", "room"), (expected[0], extra))


def score(samples, planner=rules):
    counts = Counter()
    errors = []
    for case in samples:
        tasks = planner(case.message).tasks
        labels = tuple(t.kind for t in tasks)
        deps = [(i, t.after) for i, t in enumerate(tasks) if t.after is not None]
        correct = labels == case.intents and deps == ([case.dependency] if case.dependency else [])
        counts["requests"] += 1
        counts["exact_plan"] += correct
        if len(case.intents) > 1:
            counts["multi_expected"] += len(case.intents)
            counts["multi_found"] += sum((Counter(labels) & Counter(case.intents)).values())
        if case.items:
            counts["room_expected"] += 1
            actual = []
            for task in tasks:
                if task.kind == "room":
                    actual = update_items(task.params["phrases"], [])
            matched = {i["service"]: i["quantity"] for i in actual} == dict(case.items)
            counts["room_exact"] += matched
            correct &= matched
        if not correct:
            errors.append(case.message)
    return {**counts, "errors": errors}


def live():
    from backend.app import HotelApp, DEMO_CODE
    if not os.getenv("HOTEL_AMAP_WEB_KEY") or os.getenv("HOTEL_CITY") not in ("青岛", "青岛市"):
        raise ValueError("请配置青岛市与高德 Web 服务")
    counts = Counter()
    failures = []
    with tempfile.TemporaryDirectory() as directory:
        hotel = HotelApp(Path(directory) / "eval.sqlite3", "test", demo=True)
        assistant = hotel.assistant
        assistant.travel.redis = None
        token = hotel.store.exchange(DEMO_CODE)
        amap = assistant.travel.amap
        original = amap.get

        def counted(path, **params):
            sleep(0.35)
            counts["api_operations"] += 1
            response = original(path, **params)
            counts["api_ok"] += 1
            return response

        amap.get = counted
        for case in list(cases())[:120]:
            previous = counts["api_operations"]
            reply = assistant.chat({"message": case.message}, token)
            counts["scenarios"] += 1
            counts["with_api_call"] += previous != counts["api_operations"]
            if reply["kind"] == "clarify" and reply.get("places"):
                counts["selection_prompt"] += 1
                before_choice = counts["api_operations"]
                # This fixture simulates a user choosing the first displayed candidate.
                # The production agent always waits for an explicit selection.
                reply = assistant.chat({"message": "第一个"}, token)
                counts["selection_with_api_call"] += before_choice != counts["api_operations"]
                if reply["kind"] == "travel":
                    counts["after_selection"] += 1
            elif reply["kind"] == "travel":
                counts["direct_result"] += 1
            if reply["kind"] == "travel" and not reply["travel"].get("stale"):
                counts["fresh_result"] += 1
            else:
                failures.append({"question": case.message, "kind": reply["kind"]})
    return {**counts, "failures": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="实际请求高德，消耗 Web 服务配额")
    parser.add_argument("--models", action="store_true", help="启用已配置的模型路由")
    args = parser.parse_args()
    if args.models or args.live:
        load_local_config(Path(__file__).resolve().parents[1] / ".env")
    result = {"synthetic": score(cases(), plan_message if args.models else rules)}
    if args.live:
        result["amap"] = live()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
