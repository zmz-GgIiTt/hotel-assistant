"""Assistant orchestration, confirmation drafts, and the staff knowledge review queue."""

import secrets

from assistant.agent import route_intent
from assistant.amap import PLACE_TYPES, POI_ID, place_category
from assistant.graph_answer import GraphAnswer
from assistant.graph_store import GraphStoreError
from assistant.knowledge import DEMO_ARTICLES, GroundedAnswer, normalize, retrieve
from assistant.knowledge_publish import KnowledgePublisher
from assistant.travel import TRAVEL_LABELS, TravelProvider
from backend.store import CATALOG, Problem, integer, now, text


NAVIGATION_MESSAGES = {
    "feedback": "可以打开反馈页填写并提交。",
    "requests": "可以打开服务进度查看分配和处理节点。",
    "request": "可以打开服务请求页选择项目。",
}


class Assistant:
    def __init__(self, store, demo=False, travel=None, *, graph_search=None):
        self.store = store
        self.travel = travel or TravelProvider()
        self.grounding = GroundedAnswer()
        self.graph_answer = GraphAnswer(graph_search, self.grounding) if graph_search is not None else None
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
        self.publisher = KnowledgePublisher(store, graph_search, demo)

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

        intent = route_intent(question)
        if intent.kind == "navigate":
            return self.transfer(intent.target, NAVIGATION_MESSAGES[intent.target], guest)
        if intent.kind == "draft":
            if not guest:
                return self.transfer("request", "", False)
            if not 1 <= intent.fields["quantity"] <= 10:
                return {"kind": "message", "message": "一次可提交 1 至 10 件。请告诉我要申请的数量。"}
            return self.new_draft(token, intent.fields)
        if intent.kind == "travel":
            return self.travel_answer(intent.target, intent.fields, token, guest)
        return self.hotel_answer(question, token, stay)

    @staticmethod
    def transfer(target, message, guest):
        if not guest:
            return {"kind": "restricted", "message": "此功能仅向住客开放，请扫描有效客房码。"}
        return {"kind": "navigate", "message": message, "target": target}

    def travel_answer(self, kind, fields, token, guest):
        if kind != "weather" and not guest:
            return {"kind": "restricted", "message": "游客可查询本地天气及公开酒店信息。其他旅行查询需扫描客房码。"}
        if kind == "places":
            return self.place_answer(fields, token)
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

    def place_answer(self, fields, token):
        keyword = text(fields, "keyword", 80, optional=True)
        category = text(fields, "category", 12, optional=True) or place_category(keyword)
        if category != "any" and category not in PLACE_TYPES:
            raise Problem(400, "地点分类须为 any、food 或 scenic")
        near = fields.get("near", "")
        if isinstance(near, dict):
            poi_id = text(near, "place_id", 48)
            if not POI_ID.fullmatch(poi_id):
                raise Problem(400, "地标 ID 格式有误")
            near = {"place_id": poi_id}
        else:
            near = text(fields, "near", 80, optional=True)
        if not keyword and category == "any":
            return {"kind": "clarify", "message": "请填写地点关键词或选择地点分类。", "travel_kind": "places"}
        result = self.travel.query("places", keyword, near, self.policy()["ttl_seconds"], category=category)
        with self.store.connection() as db:
            self.store.current_stay(db, token, required=True)
        if "summary" not in result:
            response = {field: result[field] for field in ("message", "places", "select_field") if field in result}
            return {"kind": result.get("kind", "message"), "travel_kind": "places", **response}
        fields = ("summary", "source", "observed_at", "stale")
        return {
            "kind": "travel", "message": result["summary"],
            "travel": {field: result[field] for field in fields},
            "places": result["places"], "map": result["map"],
        }

    def hotel_evidence(self, question, resident):
        scope = None
        if self.graph_answer is not None:
            scope = self.publisher.scope(resident)
            try:
                answer, records = self.graph_answer.answer(question, resident=resident, scope=scope)
            except GraphStoreError:
                pass
            else:
                if scope != self.publisher.scope(resident):
                    return "", []
                fields = ("chunk_id", "title", "document_id", "document", "version", "updated_at")
                return answer, [{field: row[field] for field in fields} for row in records]
        with self.store.connection() as db:
            records = retrieve(self.publisher.fallback_articles(db, resident), question)
        answer = self.grounding.answer(question, records) if records else ""
        if scope is not None and scope != self.publisher.scope(resident):
            return "", []
        return answer, [{"title": row["title"], "updated_at": row["updated_at"]} for row in records]

    def hotel_answer(self, question, token, stay):
        answer, sources = self.hotel_evidence(question, stay is not None)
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
            "sources": sources,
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
            articles = self.publisher.articles(db)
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
        values = (title, keywords, content, visibility, now())
        with self.store.connection(write=True) as db:
            if data.get("id") is None:
                article_id = db.execute("""
                    INSERT INTO knowledge (title, keywords, content, visibility, updated_at) VALUES (?, ?, ?, ?, ?)
                """, values).lastrowid
            else:
                article_id = integer(data, "id", 1, 2**53 - 1)
                changed = db.execute("""
                    UPDATE knowledge SET title = ?, keywords = ?, content = ?, visibility = ?, updated_at = ? WHERE id = ?
                """, (*values, article_id)).rowcount
                if not changed:
                    raise Problem(404, "未找到需要更新的酒店资料")
            self.publisher.record(db, article_id)
        return article_id

    def change_publication(self, data, action):
        article_id = integer(data, "id", 1, 2**53 - 1)
        if action == "retry" and self.publisher.graph is None:
            raise Problem(409, "请先启用图谱问答再重试索引")
        self.publisher.change(article_id, action)

    def resolve_review(self, data):
        review_id = integer(data, "id", 1, 2**53 - 1)
        resolution = text(data, "resolution", 10)
        if resolution not in ("updated", "ignored"):
            raise Problem(400, "请选择审核结果")
        with self.store.connection(write=True) as db:
            if not db.execute("UPDATE reviews SET state = ? WHERE id = ?", (resolution, review_id)).rowcount:
                raise Problem(404, "未找到知识审核记录")
