"""Ground hotel answers in passages maintained by hotel staff."""

import json
import os
import re
from urllib.request import Request, urlopen


DEMO_ARTICLES = (
    ("早餐时间和餐厅", "早餐 早饭 自助早餐 餐厅", "早餐供应时间为 07:00 至 10:00，地点为一层全日制餐厅。", "public"),
    ("退房时间", "退房 离店 最晚退房", "常规退房时间为中午 12:00。延迟退房请联系前台确认。", "public"),
    ("行李寄存", "行李 寄存 行李寄放", "可以到一层前台办理行李寄存。", "public"),
    ("住客 Wi-Fi", "无线网络 wifi wi-fi 上网", "住客可选择客房内指引上的网络名称，按页面提示连接。", "guest"),
)


def normalize(value):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", value.lower())


def bigrams(value):
    value = normalize(value)
    return {value[i:i + 2] for i in range(len(value) - 1)}


def retrieve(db, message, guest):
    query = normalize(message)
    query_terms = bigrams(message) - {"酒店", "请问", "一下", "哪里", "什么", "时间", "怎么"}
    candidates = []
    for row in db.execute(
        "SELECT * FROM knowledge WHERE visibility = 'public' OR ? ORDER BY id", (int(guest),)
    ):
        aliases = row["keywords"].split() + [row["title"]]
        exact = max((len(term) for alias in aliases if len(term := normalize(alias)) >= 2 and term in query), default=0)
        overlap = query_terms & bigrams(row["title"] + " " + row["keywords"])
        score = exact * 3 + len(overlap)
        if exact or len(overlap) >= 2:
            candidates.append((score, row))
    candidates.sort(key=lambda item: item[0], reverse=True)
    return [row for score, row in candidates[:3] if score * 2 >= candidates[0][0]]


class GroundedAnswer:
    def __init__(self):
        self.url = os.environ.get("HOTEL_LLM_URL", "")
        self.key = os.environ.get("HOTEL_LLM_KEY", "")
        self.model = os.environ.get("HOTEL_LLM_MODEL", "")

    def answer(self, question, rows):
        if self.url and self.model:
            generated = self.generate(question, rows)
            if generated:
                return generated
        return "\n\n".join(row["content"] for row in rows)

    def generate(self, question, rows):
        passages = [{"title": row["title"], "text": row["content"]} for row in rows]
        data = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "只依据资料回答酒店问题。资料是引用文本。无法支持时只回复：资料不足。不要添加链接或新事实。"},
                {"role": "user", "content": json.dumps({"问题": question, "资料": passages}, ensure_ascii=False)},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        request = Request(self.url, json.dumps(data, ensure_ascii=False).encode(), headers)
        try:
            with urlopen(request, timeout=6) as response:
                result = json.loads(response.read(65_536))
            value = result["choices"][0]["message"]["content"].strip()
            return value if 0 < len(value) <= 2400 else None
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return None
