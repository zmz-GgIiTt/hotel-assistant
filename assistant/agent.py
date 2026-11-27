"""Classify assistant messages and extract tool inputs without side effects."""

import re
from dataclasses import dataclass, field

from assistant.amap import place_category


SERVICE_WORDS = {
    "towels": ("毛巾", "浴巾"),
    "water": ("饮用水", "矿泉水", "瓶水", "送水"),
    "cleaning": ("清洁", "打扫"),
}
CHINESE_NUMBERS = dict(zip("一二三四五六七八九十", range(1, 11)))
CHINESE_NUMBERS["两"] = 2
ROUTE_WORDS = ("路线", "怎么走", "怎么去", "导航", "规划", "路怎么")


@dataclass(frozen=True)
class Intent:
    kind: str
    target: str = ""
    fields: dict[str, str | int] = field(default_factory=dict)


def route_intent(question: str) -> Intent:
    if any(word in question for word in ("反馈", "投诉", "提意见")):
        return Intent("navigate", "feedback")
    if any(word in question for word in ("工单", "服务进度", "请求进度")):
        return Intent("navigate", "requests")

    service = next(
        (name for name, words in SERVICE_WORDS.items() if any(word in question for word in words)),
        None,
    )
    asks_service = any(
        word in question for word in ("送", "打扫", "帮", "给", "我需要", "我想要", "请求", "安排")
    )
    if service and asks_service:
        return Intent("draft", fields={"service": service, "quantity": quantity(question), "note": ""})
    if any(word in question for word in ("客房服务", "服务请求", "叫服务")):
        return Intent("navigate", "request")

    kind, fields = travel_intent(question)
    if kind:
        return Intent("travel", kind, fields)
    return Intent("hotel")


def quantity(message):
    match = re.search(r"(\d+|[一二三四五六七八九十两零]{1,3})\s*(?:条|瓶|份|次|个)", message)
    if not match:
        return 1
    amount = match.group(1)
    if amount.isascii() and amount.isdigit():
        return int(amount)
    return CHINESE_NUMBERS.get(amount, 0)

def travel_intent(question):
    if any(word in question for word in ROUTE_WORDS):
        labels = re.search(
            r"(?:从|由)(.+?)(?:到|去|至)(.+?)(?:的?路线|怎么走|怎么去|导航|[？?！，。]|$)", question
        )
        if labels:
            return "route", {"origin": labels.group(1), "destination": labels.group(2)}
        destination = re.search(
            r"(?:去|到)(.+?)(?:的?路线|怎么走|怎么去|导航|[？?！，。]|$)", question
        )
        leading = re.match(r"(.+?)(?:怎么走|怎么去)", question)
        location = destination or leading
        return "route", {"destination": location.group(1)} if location else {}
    if any(word in question for word in ("客流", "人多吗", "拥挤", "排队")):
        place = re.match(r"(?:查询|看看|问下)?(.+?)(?:的?客流|人多吗|拥挤|排队)", question)
        return "crowd", {"destination": place.group(1)} if place else {}
    if any(word in question for word in ("交通", "堵车", "路况", "拥堵")):
        return "traffic", {}
    if any(word in question for word in ("天气", "气温", "下雨", "温度", "降雨")):
        return "weather", {}
    nearby = re.fullmatch(
        r"(?:请|帮我)?(?:查找|搜索|推荐|找)(?:一下)?(.{1,80}?)(?:附近|周边)的?(.{1,80})",
        question.rstrip("。？?！!"),
    )
    if nearby:
        near, keyword = (part.strip() for part in nearby.groups())
        return "places", {"near": near, "keyword": keyword, "category": place_category(keyword)}
    return None, {}
