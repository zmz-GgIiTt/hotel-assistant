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
ROUTE_WORDS = ("路线", "怎么走", "怎么去", "怎么开车", "怎么驾车", "导航", "规划", "路怎么", "步行到", "驾车到", "开车到")
ROUTE_SUFFIX = r"(?:的?(?:步行|走路|驾车|开车)?路线|怎么(?:走|去|开车|驾车)|导航|[？?！，。]|$)"
ROAD_QUERY = re.compile(r"(?:请问|帮我)?(?:查询|查一下|查查|看看)?(.+?)(?:的|现在|今天)?(?:路况|交通|堵车|拥堵|堵吗)")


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
        fields = {}
        if any(word in question for word in ("驾车", "开车")):
            fields["mode"] = "driving"
        elif any(word in question for word in ("步行", "走路")):
            fields["mode"] = "walking"
        labels = re.search(r"(?:从|由)(.+?)(?:到|去|至)(.+?)" + ROUTE_SUFFIX, question)
        if labels:
            origin = re.sub(r"(?:驾车|开车|步行|走路)$", "", labels.group(1)).strip()
            return "route", {**fields, "origin": origin, "destination": labels.group(2).strip()}
        destination = re.search(r"(?:去|到)(.+?)" + ROUTE_SUFFIX, question)
        leading = re.match(r"(.+?)(?:怎么走|怎么去|怎么开车|怎么驾车)", question)
        location = destination or leading
        if location:
            fields["destination"] = re.sub(r"^(?:步行|走路|驾车|开车)", "", location.group(1)).strip()
        return "route", fields
    if any(word in question for word in ("客流", "人多吗", "拥挤", "排队")):
        place = re.match(r"(?:查询|看看|问下)?(.+?)(?:的?客流|人多吗|拥挤|排队)", question)
        return "crowd", {"destination": place.group(1)} if place else {}
    if any(word in question for word in ("交通", "堵车", "路况", "拥堵", "堵吗")):
        match = ROAD_QUERY.match(question)
        road = match.group(1).strip() if match else ""
        if road.endswith(("附近", "周边")):
            return "traffic", {"near": road[:-2]}
        return "traffic", {"road": road} if road and road not in {"现在", "今天", "市区"} else {}
    if any(word in question for word in ("天气", "气温", "下雨", "温度", "降雨", "晴吗")):
        forecast = any(word in question for word in ("明天", "后天", "未来", "预报", "这几天"))
        return "weather", {"forecast": True} if forecast else {}
    normalized = question.rstrip("。？?！!")
    nearby = re.fullmatch(
        r"(?:请|帮我)?(?:查找|搜索|推荐|找)(?:一下)?(.{1,80}?)(?:附近|周边)的?(.{1,80})",
        normalized,
    )
    if nearby:
        near, keyword = (part.strip() for part in nearby.groups())
        return "places", {"near": near, "keyword": keyword, "category": place_category(keyword)}
    enquiry = re.fullmatch(r"(.{1,80}?)(?:附近|周边)(?:有(?:没有)?)(?:什么|哪些)?(.{1,80})", normalized)
    if enquiry:
        near, keyword = (part.strip() for part in enquiry.groups())
        category = place_category(keyword)
        if category != "any":
            return "places", {"near": near, "keyword": keyword, "category": category}
    return None, {}
