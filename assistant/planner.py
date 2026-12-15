"""Bounded task plans for the hotel workflow. The model cannot name a write API."""

import json
import os
import re
from collections import Counter
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from assistant.agent import CHINESE_NUMBERS, route_intent
from assistant.room import NAMES, PRICE, room_phrase, update_items, validated
from backend.store import Problem


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["hotel", "places", "route", "weather", "traffic", "crowd", "room",
                  "feedback", "requests", "request", "image", "clarify"]
    text: str = Field(max_length=500)
    params: dict = Field(default_factory=dict)
    # Index into this plan. Only a route may consume an earlier POI result.
    after: int | None = Field(default=None, ge=0, le=7)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tasks: list[Task] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def check_edges(self):
        if sum(t.kind == "room" for t in self.tasks) > 1:
            raise ValueError("Only one room draft per turn")
        for index, task in enumerate(self.tasks):
            if task.after is not None and not (
                task.kind == "route" and task.after < index and self.tasks[task.after].kind == "places"
            ):
                raise ValueError("Invalid route dependency")
        return self


CHOICE = re.compile(r"第([一二三四五六七八九十两\d]+)(?:个|家|处|项|条|$)")
DURATION = re.compile(
    r"(?:大概|大约)?(?:需要|要|得用|得|用时|有)?(?:多长时间|多久|几分钟|多少分钟|多远)"
    r"|(?<=步行|走路|打车|开车|驾车|坐车)时间"
)
NEAR = re.compile(r"(?:附近|周边).{0,26}?(景点|景区|美食|小吃|餐厅|餐馆|饭店|海鲜|咖啡|公园)")
SEARCH_PREFIX = re.compile(
    r"^(?:请问|请|我想|想|能不能|帮我|帮忙|找个|找一下|查一下|查找|查查|查询|查|推荐|看看|看|找|搜索|搜|"
    r"几个|一个|一下|个|家|先|再|问)+"
)
NEXT_ACTION = r"帮我|请|查|送|拿|给|来|看|推荐|找|打开|问|打车|去|要|安排|天气|早餐|退房|路况"
SPLIT = re.compile(
    r"[，,。；;！？?!、\n]+|(?:然后|顺便|另外(?!付费|收费|花钱|要钱|计费)|同时|并且|还有|以及|接着)"
    rf"|(?<=.)(?=再(?:{NEXT_ACTION}))"
    rf"|(?:和|并)(?=(?:{NEXT_ACTION}|周边|附近))"
)
KNOWN_HOTEL = re.compile(r"早餐|退房|行李|寄存|无线|wifi|上网|入住|停车|健身房|泳池|餐厅|房费|热水|叫醒|洗衣|儿童床|婴儿床", re.I)
PROGRESS = re.compile(
    r"工单|服务进度|请求进度|催一下|催单|没送[来达过到]|刚.{0,12}单.{0,8}送到"
    rf"|(?:{NAMES}|物品|东西|服务|申请的|叫的).{{0,12}}还没到"
)
WALK = re.compile(r"步行|走路|走过去|走到")
REFERENCE = {"", "过去", "去", "那里", "那儿", "景点", "这个地方", "从酒店", "从酒店出发", "路上", "路程"}
MODES = {"打车": "driving", "驾车": "driving", "开车": "driving", "坐车": "driving",
         "步行": "walking", "走路": "walking"}


def mode_for(phrase):
    if WALK.search(phrase):
        return "walking"
    return next((mode for word, mode in MODES.items() if word in phrase), None)


def ordinal(phrase):
    match = CHOICE.search(phrase)
    if not match:
        return None
    raw = match[1]
    return int(raw) if raw.isdigit() else CHINESE_NUMBERS.get(raw, 0)


def classify(phrase, active):
    if active and re.fullmatch(r"确认|好的?|就这样|提交|下单|确认提交", phrase):
        return Task(kind="clarify", text="请在最新草稿上点「确认提交」。还缺数量时请先补充。")
    if re.search("反馈|投诉|提意见", phrase):
        return Task(kind="feedback", text=phrase)
    if PROGRESS.search(phrase):
        return Task(kind="requests", text=phrase)
    if (PRICE.search(phrase) and re.search(NAMES, phrase)) or ("停车" in phrase and DURATION.search(phrase)):
        return Task(kind="hotel", text=phrase)
    if room_phrase(phrase, active):
        return Task(kind="room", text=phrase, params={"phrases": [phrase]})
    if ordinal(phrase) is not None and not re.search("第[一二三四五六七八九十]+(?:天|层|次|晚|楼)", phrase):
        return Task(kind="route", text=phrase, params={"choice": ordinal(phrase)})
    near = NEAR.search(phrase)
    if near and not re.search("堵|路况|路线|怎么走", phrase):
        keyword = near[1]
        food = keyword in ("美食", "小吃", "餐厅", "餐馆", "饭店", "海鲜", "咖啡")
        if re.search(r"带孩子|亲子|小孩", phrase):
            keyword = "亲子" if not food else "亲子餐厅"
        label = SEARCH_PREFIX.sub("", phrase[:near.start()])
        return Task(kind="places", text=phrase, params={
            "keyword": keyword, "near": label or "酒店", "category": "food" if food else "scenic",
        })
    if DURATION.search(phrase) and re.search("去|到|车|步行|走路|路程|路上", phrase):
        cut = DURATION.split(phrase, 1)[0]
        cut = re.sub("打车|开车|驾车|坐车|步行|走路|一下|看看|帮我|查询|查|请问|走(?=到|过去)", "", cut)
        cut = re.sub("^(?:再|想|我想|先|看|问)+", "", cut)
        endpoints = re.search(r"从(.+?)(?:到|去|至)(.+)", cut)
        dest = re.search(r"(?:去|到|至)(.+)", cut)
        params = {"mode": mode_for(phrase) or "driving"}
        if endpoints:
            params.update(origin=endpoints[1], destination=endpoints[2])
        elif dest:
            params["destination"] = dest[1]
        elif cut not in REFERENCE:
            params["destination"] = cut
        return Task(kind="route", text=phrase, params=params)
    intent = route_intent(phrase)
    if intent.kind == "travel":
        return Task(kind=intent.target, text=phrase, params=intent.fields)
    if intent.kind == "navigate":
        return Task(kind=intent.target, text=phrase)
    return Task(kind="hotel", text=phrase)


def rules(message, active=False):
    parts = []
    for part in SPLIT.split(message):
        phrase = part.strip()
        near = NEAR.search(phrase)
        if near and re.match(r"(开车|打车|步行|驾车)要?多久", phrase[near.end():]):
            parts.extend([phrase[:near.end()], phrase[near.end():]])
        elif phrase:
            parts.append(phrase)
    # Keep a leading noun with its modifier ("拖鞋再给我加两双").
    merged = []
    for part in parts:
        if merged and part.startswith("再") and re.fullmatch(rf"(?:{NAMES}|麻烦|请|帮我|能|能不能|可以|可不可以|能否)", merged[-1]):
            merged[-1] += part
        else:
            merged.append(part)
    tasks = []
    room = source = None
    for phrase in merged or [message]:
        task = classify(phrase, active or room is not None)
        if task.kind == "hotel" and tasks and tasks[-1].kind == "hotel":
            tasks[-1].text += "，" + phrase
            continue
        if task.kind == "room":
            if room is not None:
                room.params["phrases"].append(phrase)
                room.text += "，" + phrase
                continue
            room = task
        if task.kind == "route" and task.params.get("destination", "") in REFERENCE:
            task.after = source
        if task.kind == "places":
            source = len(tasks)
        tasks.append(task)
    if len(tasks) == 1 and tasks[0].kind == "hotel":
        tasks[0].text = message
    if len(tasks) > 8:
        return Plan(tasks=[Task(kind="clarify", text="一次最多处理八项需求，请分开发送。")])
    return Plan(tasks=tasks)


INSTRUCTION = """你是酒店助手的意图路由器，只提取用户明确要求的任务，输出一个 JSON 对象 {"tasks":[{"kind":"任务类型","text":"原文片段","params":{}}]}。
每个 text 必须从 message 连续原样复制。按请求顺序输出，最多八项。只做分类，不回复用户、不编造问题、不追加追问。禁止执行工单。
hotel 酒店资料问答。requests 查看之前申请的服务、催单、物品送达进度。feedback 投诉或建议。request 打开服务菜单。这些类型 params 为空对象。
places 找地点。keyword、near 从原文摘取，未提到中心可省略 near。餐馆、咖啡和吃喝的 category 为 food，景点为 scenic，其余为 any。
route 怎么去或问路程用时，mode 步行是 walking，坐车是 driving。origin、destination 用原文地名。若去的是本句搜索结果，省略 destination，用任务字段 after 指向 places 的下标，从 0 开始。
traffic 仅限道路拥堵查询，使用 road 或 near。weather 查天气，明天用 forecast 布尔值 true。
room 申请或修改客房用品或清洁，合并为一项，params.phrases 列出原文中的服务片段，完整保留数量、否定和修改词。已有草稿由服务端处理。只有完全无法理解时才单独输出 clarify。
示例「中山路哪儿能喝茶，再拿一条毛巾」输出 {"tasks":[{"kind":"places","text":"中山路哪儿能喝茶","params":{"keyword":"茶","near":"中山路","category":"food"}},{"kind":"room","text":"拿一条毛巾","params":{"phrases":["拿一条毛巾"]}}]}。
示例「台东有啥小吃，打车过去几分钟」输出 {"tasks":[{"kind":"places","text":"台东有啥小吃","params":{"keyword":"小吃","near":"台东","category":"food"}},{"kind":"route","text":"打车过去几分钟","params":{"mode":"driving"},"after":0}]}。"""


def model_plan(prefix, message, active):
    url = os.environ.get(prefix + "_URL", "")
    model = os.environ.get(prefix + "_MODEL", "")
    if not url or not model:
        return None
    key = os.environ.get(prefix + "_KEY")
    try:
        local = urlsplit(url).hostname in {"127.0.0.1", "localhost", "::1"}
        # Local model loading and generation can exceed the remote timeout.
        timeout = httpx.Timeout(60, connect=2) if local else 6
        result = httpx.post(url, timeout=timeout, trust_env=not local, follow_redirects=False,
            headers={"Authorization": f"Bearer {key}"} if key else {},
            json={"model": model, "temperature": 0, "max_tokens": 800,
                  "response_format": {"type": "json_object"},
                  "messages": [{"role": "system", "content": INSTRUCTION},
                               {"role": "user", "content": json.dumps(
                                   {"message": message, "has_draft": active}, ensure_ascii=False)}]})
        result.raise_for_status()
        plan = Plan.model_validate_json(result.json()["choices"][0]["message"]["content"])
        for task in plan.tasks:
            if task.kind in ("image", "crowd") or not task.text or task.text not in message:
                return None
            if task.kind == "room":
                if set(task.params) - {"phrases", "items"}:
                    return None
                phrases = task.params.get("phrases")
                if not isinstance(phrases, list) or not 1 <= len(phrases) <= 10:
                    return None
                if not all(isinstance(p, str) and p in message and room_phrase(p, active) for p in phrases):
                    return None
                if "items" in task.params:
                    stated = validated(task.params.pop("items"), complete=True)
                    if active or stated != update_items(phrases, []):
                        return None
            elif task.kind == "clarify":
                task.text = "请再说明要查询的地点或客房需求。"
            else:
                allowed = {"places": {"keyword", "near", "category"}, "route": {"origin", "destination", "mode"},
                           "weather": {"forecast"}, "traffic": {"near", "road"}}.get(task.kind, set())
                for k, v in task.params.items():
                    if k not in allowed:
                        return None
                    if k == "forecast":
                        if type(v) is not bool:
                            return None
                    elif not isinstance(v, str) or not 1 <= len(v) <= 80:
                        return None
                    elif k == "mode":
                        if v not in ("driving", "walking"):
                            return None
                    elif k == "category":
                        if v not in ("food", "scenic", "any"):
                            return None
                    elif v not in message and v != "酒店":
                        return None
        return plan
    except (httpx.HTTPError, Problem, ValueError, KeyError, TypeError, IndexError):
        return None


def route_with_source(message, active=False):
    """Return the executed plan and its origin without storing the guest message."""
    initial = rules(message, active)
    required = Counter(t.kind for t in initial.tasks
                       if t.kind != "hotel" or KNOWN_HOTEL.search(t.text) or PRICE.search(t.text))
    if required.total() == len(initial.tasks):
        return initial, "rules"
    original = next((t for t in initial.tasks if t.kind == "room"), None)
    attempted = False
    for prefix, source in (("HOTEL_QWEN", "qwen"), ("HOTEL_DEEPSEEK", "deepseek")):
        if not (os.getenv(prefix + "_URL") and os.getenv(prefix + "_MODEL")):
            continue
        attempted = True
        other = model_plan(prefix, message, active)
        if not other or any(t.kind == "clarify" for t in other.tasks):
            continue
        if required - Counter(t.kind for t in other.tasks):
            continue
        # Never let a fragment of a fee or progress inquiry become a new draft.
        proposed = next((t for t in other.tasks if t.kind == "room"), None)
        if proposed:
            if not original:
                continue
            proposed.params = original.params
            proposed.text = original.text
        return other, source
    return initial, "fallback" if attempted else "rules"


def plan_message(message, active=False):
    return route_with_source(message, active)[0]
