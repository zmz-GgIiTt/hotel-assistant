"""Room-service dialogue. Only the separate confirmation endpoint can create a ticket."""

import json
import re
import secrets
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from assistant.agent import CHINESE_NUMBERS
from backend.store import CATALOG, Problem, digest, integer, now, text


class Item(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    service: Literal["water", "towels", "cleaning", "slippers"]
    quantity: int | None = Field(default=None, ge=1, le=10)


ALIASES = {"矿泉水": "water", "饮用水": "water", "水": "water",
           "浴巾": "towels", "毛巾": "towels", "拖鞋": "slippers",
           "打扫": "cleaning", "清洁": "cleaning", "保洁": "cleaning"}
NAMES = "|".join(ALIASES)
NUMBER = r"-?\d+|[零一二三四五六七八九十两]+"
UNIT = r"条|瓶|双|次|个|份"
ITEM = re.compile(rf"(?:(?P<count>{NUMBER})\s*(?:{UNIT})\s*(?:干净的?|一次性|新的?)?)?(?P<name>{NAMES})")
EACH = re.compile(rf"各(?:要|来|送)?\s*({NUMBER})\s*(?:{UNIT})")
NEW_AMOUNT = re.compile(rf"(?:换成|改为|改成|变成|改到)\s*({NUMBER})\s*(?:{UNIT})?")
PRICE = re.compile("多少钱|收费|付费|免费|价格|花钱|要钱|怎么计费")
AMOUNT = re.compile(rf"({NUMBER})\s*(?:{UNIT})?")
CHANGE = re.compile(r"换成|改为|改成|变成|再加|加上|追加|增加|再来|多送|加|取消|不要|不用|去掉|少送|减少")
CANCEL = re.compile(r"^(?:全部|都)?(?:算了|取消|不用了|不要了|取消草稿|取消申请|取消客房服务)[吧了]?$")
WANTS = re.compile(r"送|打扫|帮忙清洁|(?:清洁|保洁)(?:一下|下|一次)(?:吧|好吗|可以吗)?$|给|需要|我想要|我要|安排|来|拿|补|麻烦|请|申请|要[一两二三四五六七八九十\d]")
UNITS = {"water": "瓶", "towels": "条", "slippers": "双", "cleaning": "次"}


def room_phrase(phrase, active=False):
    if active and (CANCEL.fullmatch(phrase) or re.fullmatch(
            rf"(?:就|要|再|那就|来|给我|帮我)?(?:{CHANGE.pattern})?(?:{NUMBER})\s*(?:{UNIT})?(?:吧|就行|就好)?", phrase)):
        return True
    if PRICE.search(phrase) or re.search(r"热水器|热水|冷水|水果|水族|水上(?!来)|海水|水壶|水龙头", phrase):
        return False
    matches = list(ITEM.finditer(phrase))
    if not matches:
        return False
    return bool(EACH.search(phrase) or WANTS.search(phrase) or CHANGE.search(phrase) or any(m["count"] for m in matches)
                or (active and re.fullmatch(rf"(?:{NAMES})(?:呢|吧)?", phrase)))


def amount(value):
    if value is None:
        return None
    return int(value) if value.lstrip("-").isdigit() else CHINESE_NUMBERS.get(value, 0)


def validated(items, *, complete=False):
    try:
        parsed = [Item.model_validate(item) for item in items] if isinstance(items, list) else []
    except ValidationError:
        raise Problem(400, "每种服务的数量须为 1 至 10。") from None
    if not parsed or len({item.service for item in parsed}) != len(parsed):
        raise Problem(400, "请检查服务清单并合并相同项目。")
    if complete and any(item.quantity is None for item in parsed):
        raise Problem(400, "请补齐每项服务的数量。")
    return [item.model_dump() for item in parsed]


def update_items(phrases, previous):
    """Apply operations in order. An unspecified quantity remains a missing slot."""
    items = {item["service"]: item["quantity"] for item in previous}
    for phrase in phrases:
        if CANCEL.fullmatch(phrase):
            items.clear()
            continue
        matches = list(ITEM.finditer(phrase))
        if not matches:
            missing = [k for k, v in items.items() if v is None]
            targets = missing or list(items)
            unit = re.search(UNIT, phrase)
            if unit:
                targets = [k for k in targets if UNITS[k] == unit[0]]
            if len(targets) != 1:
                raise Problem(400, "请说明要改哪一项，例如「水改成三瓶」。")
            name = targets[0]
            count = AMOUNT.search(phrase)
            change(items, name, amount(count[1]) if count else None, phrase)
            continue
        each = EACH.search(phrase)
        if each and len(matches) > 1:
            if any(m["count"] for m in matches) or CHANGE.search(phrase):
                raise Problem(400, "请分别说明每种物品的数量。")
            for match in matches:
                change(items, ALIASES[match["name"]], amount(each[1]), phrase)
            continue
        if len(matches) == 2 and re.search(r"换成|改成|改为", phrase[matches[0].end():matches[1].start()]):
            old, new = (ALIASES[m["name"]] for m in matches)
            if old not in items:
                raise Problem(400, "当前草稿里找不到要替换的物品，请核对清单。")
            prior = items.pop(old)
            items[new] = amount(matches[1]["count"]) if matches[1]["count"] else prior
            continue
        for index, match in enumerate(matches):
            name = ALIASES[match["name"]]
            end = matches[index+1].start() if index+1 < len(matches) else len(phrase)
            suffix = phrase[match.end():end]
            prefix = phrase[:match.start()] if index == 0 else ""
            if index+1 < len(matches) and suffix in ("和", "以及", "再加", "加", "还有", "并"):
                suffix = ""
            revised = NEW_AMOUNT.search(suffix)
            count = amount(revised[1] if revised else match["count"])
            if count is None and (m := re.search(rf"({NUMBER})\s*(?:{UNIT})", suffix)):
                count = amount(m[1])
            if count is None and name == "cleaning":
                count = 1
            change(items, name, count, prefix + suffix)
    return validated([{"service": k, "quantity": v} for k, v in items.items()]) if items else []


def change(items, name, count, phrase):
    if re.search("不要|不用|取消|去掉", phrase):
        items.pop(name, None)
        return
    if count is not None and not 1 <= count <= 10:
        raise Problem(400, "每种服务的数量须为 1 至 10，请重新说明。")
    if count is not None and items.get(name):
        if re.search("少送|减少", phrase):
            count = items[name] - count
        elif not NEW_AMOUNT.search(phrase) and re.search("加|再(?:帮我|给我)?(?:送|拿|来|给)|多送", phrase):
            count += items[name]
    items[name] = count


SCHEMA = """
CREATE TABLE IF NOT EXISTS assistant_lines (
    draft_id TEXT PRIMARY KEY REFERENCES assistant_drafts(id),
    session_hash TEXT NOT NULL, items TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS lines_session ON assistant_lines(session_hash);
"""


def lines(row):
    if row["items"]:
        return json.loads(row["items"])
    return [{"service": row["service"], "quantity": row["quantity"]}]


def response(row, stay):
    items = lines(row)
    missing = [CATALOG[i["service"]] for i in items if i["quantity"] is None]
    if missing:
        return {"kind": "clarify", "message": "请补充以下项目的数量（每项 1 至 10）：" + "、".join(missing),
                "missing": [i["service"] for i in items if i["quantity"] is None]}
    draft = {key: row[key] for key in ("id", "service", "quantity", "note", "version", "expires_at")}
    draft.update(title=CATALOG[row["service"]], room=stay["room"], items=items)
    return {"kind": "draft", "message": "请核对清单，确认后才会转达酒店。", "draft": draft}


class RoomAgent:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def current(db, token, stay):
        return db.execute("""
            SELECT d.*, l.items FROM assistant_drafts d JOIN assistant_lines l ON d.id=l.draft_id
            WHERE l.session_hash=? AND d.stay_id=? AND d.state IN ('pending','collecting') AND d.expires_at>?
            ORDER BY d.rowid DESC LIMIT 1
        """, (digest(token), stay["id"], now())).fetchone()

    def respond(self, token, phrases, expected):
        with self.store.connection(write=True) as db:
            stay = self.store.current_stay(db, token, required=True)
            row = self.current(db, token, stay)
            if (row and (row["id"], row["version"])) != expected:
                raise Problem(409, "草稿状态已改变，请核对最新清单。")
            try:
                items = update_items(phrases, lines(row) if row else [])
            except Problem as error:
                return {"kind": "clarify", "message": str(error)}
            if not items:
                if row:
                    db.execute("UPDATE assistant_drafts SET state='canceled' WHERE id=?", (row["id"],))
                return {"kind": "message", "draft_closed": True, "message": "当前没有待提交的服务项目。"}
            if row:
                return self.save(db, stay, token, items, row["note"], row)
            return self.save(db, stay, token, items, "", None)

    @staticmethod
    def save(db, stay, token, items, note, row):
        state = "collecting" if any(i["quantity"] is None for i in items) else "pending"
        first = items[0]
        # Legacy columns mirror the first item for single-item clients.
        values = (first["service"], first["quantity"] or 0, note, state)
        if row is None:
            key = secrets.token_urlsafe(18)
            db.execute("""INSERT INTO assistant_drafts
                (id, stay_id, service, quantity, note, state, version, expires_at)
                VALUES (?,?,?,?,?,?,1,?)""", (key, stay["id"], *values, min(now()+600, stay["expires_at"])))
        else:
            key = row["id"]
            db.execute("""UPDATE assistant_drafts SET service=?,quantity=?,note=?,state=?,version=version+1
                          WHERE id=?""", (*values, key))
        db.execute("INSERT OR REPLACE INTO assistant_lines VALUES (?,?,?)", (key, digest(token), json.dumps(items)))
        saved = db.execute("""SELECT d.*,l.items FROM assistant_drafts d JOIN assistant_lines l
                              ON d.id=l.draft_id WHERE d.id=?""", (key,)).fetchone()
        return response(saved, stay)

    def action(self, action, data, token):
        key = text(data, "id", 80)
        version = integer(data, "version", 1, 2**31-1)
        with self.store.connection(write=True) as db:
            stay = self.store.current_stay(db, token, required=True)
            row = db.execute("""SELECT d.*,l.items FROM assistant_drafts d
                LEFT JOIN assistant_lines l ON d.id=l.draft_id
                WHERE d.id=? AND d.stay_id=? AND (l.session_hash IS NULL OR l.session_hash=?)""",
                (key, stay["id"], digest(token))).fetchone()
            if not row:
                raise Problem(404, "找不到当前会话的请求草稿")
            if row["version"] != version:
                raise Problem(409, "草稿已改变，请确认最新版本")
            if row["state"] == "submitted" and action == "confirm":
                record = db.execute("SELECT * FROM requests WHERE id=?", (row["request_id"],)).fetchone()
                return self.store.request_view(db, record, stay["room"])
            if row["state"] != "pending" or row["expires_at"] <= now():
                raise Problem(409, "草稿待补充、已处理或过期，请重新核对")
            if action == "cancel":
                db.execute("UPDATE assistant_drafts SET state='canceled' WHERE id=?", (key,))
                return {"ok": True}
            if action == "revise":
                if "items" in data:
                    items = validated(data["items"], complete=True)
                elif len(lines(row)) == 1:
                    service, qty, _ = self.store.validate_request(data)
                    items = [{"service": service, "quantity": qty}]
                else:
                    raise Problem(400, "请提交完整的服务清单")
                return self.save(db, stay, token, items, text(data, "note", 200, optional=True), row)
            if action != "confirm":
                raise Problem(400, "无效的草稿操作")
            items = validated(lines(row), complete=True)
            details = (row["service"], row["quantity"], row["note"])
            receipt = self.store.add_request(db, stay, details, "assistant", f"assistant:{key}:{version}", items)
            db.execute("UPDATE assistant_drafts SET state='submitted', request_id=? WHERE id=?", (receipt["id"], key))
            return receipt
