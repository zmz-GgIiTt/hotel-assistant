"""Agent routing, confirmation drafts, and the staff knowledge review queue."""

import re
import secrets

from assistant.knowledge import DEMO_ARTICLES, GroundedAnswer, normalize, retrieve
from assistant.travel import TRAVEL_LABELS, TravelProvider
from backend.store import CATALOG, Problem, integer, now, text


SERVICE_WORDS = {"towels": ("毛巾", "浴巾"), "water": ("饮用水", "矿泉水", "瓶水", "送水"), "cleaning": ("清洁", "打扫")}
CHINESE_NUMBERS = dict(zip("一二三四五六七八九十", range(1, 11)))
CHINESE_NUMBERS["两"] = 2
ROUTE_WORDS = ("路线", "怎么走", "怎么去", "导航", "规划", "路怎么")
class Assistant:
    def __init__(self, store, demo=False, travel=None):
        self.store = store
        self.travel = travel or TravelProvider()
        self.grounding = GroundedAnswer()
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS knowledge (
                    id INTEGER PRIMARY KEY, title TEXT NOT NULL, keywords TEXT NOT NULL,
                    content TEXT NOT NULL, visibility TEXT NOT NULL, updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reviews (
                    id INTEGER PRIMARY KEY, review_key TEXT NOT NULL UNIQUE, reason TEXT NOT NULL,
                    question TEXT NOT NULL, answer TEXT NOT NULL, comment TEXT NOT NULL,
                    occurrences INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'pending',
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assistant_replies (
                    id TEXT PRIMARY KEY, stay_id INTEGER NOT NULL REFERENCES stays(id),
                    question TEXT NOT NULL, answer TEXT NOT NULL, created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assistant_drafts (
                    id TEXT PRIMARY KEY, stay_id INTEGER NOT NULL REFERENCES stays(id),
                    service TEXT NOT NULL, quantity INTEGER NOT NULL, note TEXT NOT NULL,
                    version INTEGER NOT NULL, state TEXT NOT NULL,
                    expires_at INTEGER NOT NULL, request_id INTEGER REFERENCES requests(id)
                );
                CREATE TABLE IF NOT EXISTS travel_policy (
                    id INTEGER PRIMARY KEY CHECK(id=1), threshold INTEGER NOT NULL,
                    high_seconds INTEGER NOT NULL, low_seconds INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO travel_policy VALUES (1, 20, 300, 1800);
            """)
            if demo and not db.execute("SELECT 1 FROM knowledge LIMIT 1").fetchone():
                db.executemany(
                    "INSERT INTO knowledge (title, keywords, content, visibility, updated_at) VALUES (?, ?, ?, ?, ?)",
                    [(*article, now()) for article in DEMO_ARTICLES],
                )

    def chat(self, data, token):
        question = text(data, "message", 500)
        structured = data.get("travel")
        if structured is not None and not isinstance(structured, dict):
            raise Problem(400, "旅行查询格式有误")
        with self.store.connection() as db:
            stay = self.store.current_stay(db, token)
        guest = stay is not None
        if structured is not None:
            kind = text(structured, "kind", 20)
            if kind not in TRAVEL_LABELS:
                raise Problem(400, "未知的旅行查询类型")
            return self.travel_answer(kind, structured, token, guest)

        if any(word in question for word in ("反馈", "投诉", "提意见")):
            return self.transfer("feedback", "可以打开反馈页填写并提交。", guest)
        if any(word in question for word in ("工单", "服务进度", "请求进度")):
            return self.transfer("requests", "可以打开服务进度查看分配和处理节点。", guest)

        service = next((name for name, words in SERVICE_WORDS.items() if any(word in question for word in words)), None)
        asks_service = any(word in question for word in ("送", "打扫", "帮", "给", "我需要", "我想要", "请求", "安排"))
        if service and asks_service:
            if not guest:
                return self.transfer("request", "", False)
            quantity = self.quantity(question)
            if not 1 <= quantity <= 10:
                return {"kind": "message", "message": "一次可提交 1 至 10 件。请告诉我要申请的数量。"}
            return self.new_draft(token, {"service": service, "quantity": quantity, "note": ""})
        if any(word in question for word in ("客房服务", "服务请求", "叫服务")):
            return self.transfer("request", "可以打开服务请求页选择项目。", guest)

        kind, travel_fields = self.travel_intent(question)
        if kind:
            return self.travel_answer(kind, travel_fields, token, guest)
        return self.hotel_answer(question, token, stay)

    @staticmethod
    def transfer(target, message, guest):
        if not guest:
            return {"kind": "restricted", "message": "此功能仅向住客开放，请扫描有效客房码。"}
        return {"kind": "navigate", "message": message, "target": target}

    @staticmethod
    def quantity(message):
        match = re.search(r"(\d+|[一二三四五六七八九十两零]{1,3})\s*(?:条|瓶|份|次|个)", message)
        if not match:
            return 1
        amount = match.group(1)
        if amount.isascii() and amount.isdigit():
            return int(amount)
        return CHINESE_NUMBERS.get(amount, 0)

    @staticmethod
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
        return None, {}

    def travel_answer(self, kind, fields, token, guest):
        if kind != "weather" and not guest:
            return {"kind": "restricted", "message": "游客可查询本地天气及公开酒店信息。路线、交通和客流查询需扫描客房码。"}
        destination = text(fields, "destination", 80, optional=True)
        origin = text(fields, "origin", 80, optional=True)
        if kind in ("route", "crowd") and (not destination or destination == "景点"):
            return {"kind": "clarify", "message": "请填写想去的景点或目的地。", "travel_kind": kind}
        if kind == "route":
            origin = origin or self.travel.origin
            if not origin:
                return {"kind": "clarify", "message": "请填写路线起点和目的地。", "travel_kind": kind}
        policy = self.policy()
        result = self.travel.query(kind, destination, origin, policy["ttl_seconds"])
        if kind != "weather":
            with self.store.connection() as db:
                self.store.current_stay(db, token, required=True)
        if "summary" not in result:
            return {"kind": "message", "message": result["message"]}
        return {"kind": "travel", "message": result["summary"], "travel": result}

    def hotel_answer(self, question, token, stay):
        with self.store.connection() as db:
            records = retrieve(db, question, stay is not None)
        answer = self.grounding.answer(question, records) if records else ""
        if not answer or answer.strip("。！ ") == "资料不足":
            with self.store.connection(write=True) as db:
                self.enqueue(db, "unanswered", question, "", "")
            return {"kind": "unanswered", "message": "酒店资料暂未覆盖这个问题，已记录给后台审核。需要即时帮助时，请联系前台。"}
        reply_id = None
        with self.store.connection(write=True) as db:
            if stay is not None:
                current = self.store.current_stay(db, token, required=True)
                if current["id"] != stay["id"]:
                    raise Problem(403, "当前入住会话已改变，请重新提问")
                reply_id = secrets.token_urlsafe(18)
                db.execute("DELETE FROM assistant_replies WHERE created_at < ?", (now() - 7 * 86400,))
                db.execute("INSERT INTO assistant_replies VALUES (?, ?, ?, ?, ?)", (reply_id, stay["id"], question, answer, now()))
        return {
            "kind": "answer", "message": answer, "reply_id": reply_id,
            "sources": [{"title": row["title"], "updated_at": row["updated_at"]} for row in records],
        }

    def new_draft(self, token, data):
        details = self.store.validate_request(data)
        with self.store.connection(write=True) as db:
            stay = self.store.current_stay(db, token, required=True)
            draft_id = secrets.token_urlsafe(18)
            expires_at = min(now() + 600, stay["expires_at"])
            db.execute(
                "INSERT INTO assistant_drafts VALUES (?, ?, ?, ?, ?, 1, 'pending', ?, NULL)",
                (draft_id, stay["id"], *details, expires_at),
            )
            row = db.execute("SELECT * FROM assistant_drafts WHERE id = ?", (draft_id,)).fetchone()
        return self.draft_response(row, stay)

    @staticmethod
    def draft_response(row, stay):
        draft = {key: row[key] for key in ("id", "service", "quantity", "note", "version", "expires_at")}
        draft.update(title=CATALOG[row["service"]], room=stay["room"])
        return {"kind": "draft", "message": "请确认将以下服务请求转达酒店。", "draft": draft}

    def draft_action(self, action, data, token):
        draft_id = text(data, "id", 80)
        version = integer(data, "version", 1, 2**31 - 1)
        with self.store.connection(write=True) as db:
            stay = self.store.current_stay(db, token, required=True)
            row = db.execute("SELECT * FROM assistant_drafts WHERE id = ? AND stay_id = ?", (draft_id, stay["id"])).fetchone()
            if row is None:
                raise Problem(404, "找不到当前入住的请求草稿")
            if row["version"] != version:
                raise Problem(409, "草稿已改变，请确认最新版本")
            if row["state"] == "submitted" and action == "confirm":
                record = db.execute("SELECT * FROM requests WHERE id = ?", (row["request_id"],)).fetchone()
                return self.store.request_view(db, record, stay["room"])
            if row["state"] != "pending" or row["expires_at"] <= now():
                raise Problem(409, "草稿已处理或过期，请重新发起请求")
            if action == "cancel":
                db.execute("UPDATE assistant_drafts SET state = 'canceled' WHERE id = ?", (draft_id,))
                return {"ok": True}
            if action == "revise":
                details = self.store.validate_request(data)
                db.execute(
                    "UPDATE assistant_drafts SET service = ?, quantity = ?, note = ?, version = version + 1 WHERE id = ?",
                    (*details, draft_id),
                )
                revised = db.execute("SELECT * FROM assistant_drafts WHERE id = ?", (draft_id,)).fetchone()
                return self.draft_response(revised, stay)
            details = (row["service"], row["quantity"], row["note"])
            receipt = self.store.add_request(db, stay, details, "assistant", f"assistant:{draft_id}")
            db.execute("UPDATE assistant_drafts SET state = 'submitted', request_id = ? WHERE id = ?", (receipt["id"], draft_id))
            return receipt

    def report(self, data, token):
        reply_id = text(data, "reply_id", 80)
        comment = text(data, "comment", 400, optional=True)
        with self.store.connection(write=True) as db:
            stay = self.store.current_stay(db, token, required=True)
            reply = db.execute(
                "SELECT * FROM assistant_replies WHERE id = ? AND stay_id = ?", (reply_id, stay["id"])
            ).fetchone()
            if not reply:
                raise Problem(404, "找不到可反馈的回答")
            self.enqueue(db, "incorrect", reply["question"], reply["answer"], comment, reply_id)
        return {"ok": True}

    @staticmethod
    def enqueue(db, reason, question, answer, comment, reply_id=None):
        key = f"{reason}:{reply_id or normalize(question) or question}"
        db.execute("""
            INSERT INTO reviews (review_key, reason, question, answer, comment, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(review_key) DO UPDATE SET
                occurrences = occurrences + 1, comment = excluded.comment,
                state = 'pending', updated_at = excluded.updated_at
        """, (key, reason, question, answer, comment, now()))

    def policy(self):
        active = self.store.active_stays()
        with self.store.connection() as db:
            row = db.execute("SELECT threshold, high_seconds, low_seconds FROM travel_policy WHERE id = 1").fetchone()
        ttl = row["high_seconds"] if active >= row["threshold"] else row["low_seconds"]
        return {**dict(row), "active_stays": active, "ttl_seconds": ttl}

    def update_policy(self, data):
        threshold = integer(data, "threshold", 1, 10000)
        high = integer(data, "high_seconds", 15, 86400)
        low = integer(data, "low_seconds", high, 86400)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE travel_policy SET threshold = ?, high_seconds = ?, low_seconds = ? WHERE id = 1", (threshold, high, low))

    def overview(self):
        with self.store.connection() as db:
            articles = [dict(row) for row in db.execute("SELECT * FROM knowledge ORDER BY id DESC")]
            reviews = [dict(row) for row in db.execute("""
                SELECT id, reason, question, answer, comment, occurrences, state, updated_at FROM reviews
                ORDER BY state = 'pending' DESC, updated_at DESC, id DESC LIMIT 100
            """)]
        return {"articles": articles, "reviews": reviews, "travel_policy": self.policy()}

    def update_article(self, data):
        title = text(data, "title", 100)
        keywords = text(data, "keywords", 200, optional=True)
        content = text(data, "content", 2000)
        visibility = text(data, "visibility", 10)
        if visibility not in ("public", "guest"):
            raise Problem(400, "请选择资料可见范围")
        with self.store.connection(write=True) as db:
            if data.get("id") is None:
                return db.execute("""
                    INSERT INTO knowledge (title, keywords, content, visibility, updated_at) VALUES (?, ?, ?, ?, ?)
                """, (title, keywords, content, visibility, now())).lastrowid
            article_id = integer(data, "id", 1, 2**53 - 1)
            changed = db.execute("""
                UPDATE knowledge SET title = ?, keywords = ?, content = ?, visibility = ?, updated_at = ? WHERE id = ?
            """, (title, keywords, content, visibility, now(), article_id)).rowcount
            if not changed:
                raise Problem(404, "未找到需要更新的酒店资料")
        return article_id

    def resolve_review(self, data):
        review_id = integer(data, "id", 1, 2**53 - 1)
        resolution = text(data, "resolution", 10)
        if resolution not in ("updated", "ignored"):
            raise Problem(400, "请选择审核结果")
        with self.store.connection(write=True) as db:
            if not db.execute("UPDATE reviews SET state = ? WHERE id = ?", (resolution, review_id)).rowcount:
                raise Problem(404, "未找到知识审核记录")
