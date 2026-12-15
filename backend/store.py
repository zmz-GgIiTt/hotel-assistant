"""Persistent hotel sessions, bookings, and service requests."""

import hashlib
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


CATALOG = {"towels": "补送毛巾", "water": "补送饮用水", "cleaning": "客房清洁", "slippers": "补送拖鞋"}
STAGES = ("待分配", "已分配", "处理中", "已完成")
TEAMS = ("客房部", "前台", "工程部")


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def now():
    return int(time.time())


def text(data, key, limit, optional=False):
    value = data.get(key, "")
    if not isinstance(value, str):
        raise Problem(400, f"{key} 必须是文本")
    value = value.strip()
    if (not optional and not value) or len(value) > limit:
        raise Problem(400, f"{key} 长度有误")
    return value


def integer(data, key, low, high):
    value = data.get(key)
    if type(value) is not int or not low <= value <= high:
        raise Problem(400, f"{key} 须为 {low} 至 {high} 的整数")
    return value


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS stays (
                    id INTEGER PRIMARY KEY, room TEXT NOT NULL, booking_ref TEXT NOT NULL,
                    code_hash TEXT NOT NULL UNIQUE, expires_at INTEGER NOT NULL,
                    ended_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, stay_id INTEGER NOT NULL REFERENCES stays(id),
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS requests (
                    id INTEGER PRIMARY KEY, stay_id INTEGER NOT NULL REFERENCES stays(id),
                    service TEXT NOT NULL, quantity INTEGER NOT NULL, note TEXT NOT NULL,
                    source TEXT NOT NULL, request_key TEXT NOT NULL, stage INTEGER NOT NULL,
                    team TEXT, UNIQUE(stay_id, request_key)
                );
                CREATE TABLE IF NOT EXISTS request_items (
                    request_id INTEGER NOT NULL REFERENCES requests(id),
                    service TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 10),
                    PRIMARY KEY(request_id,service)
                );
                CREATE TABLE IF NOT EXISTS request_events (
                    id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id),
                    stage INTEGER NOT NULL, timestamp INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY, stay_id INTEGER NOT NULL REFERENCES stays(id),
                    content TEXT NOT NULL, timestamp INTEGER NOT NULL
                );
            """)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def create_stay(self, room, booking_ref, hours, code=None):
        code = code or secrets.token_urlsafe(24)
        clock = now()
        expires_at = clock + hours * 3600
        with self.connection(write=True) as db:
            if db.execute(
                "SELECT id FROM stays WHERE room = ? AND ended_at IS NULL AND expires_at > ?",
                (room, clock),
            ).fetchone():
                raise Problem(409, "该客房已有有效入住，请先办理退房")
            stay_id = db.execute(
                "INSERT INTO stays (room, booking_ref, code_hash, expires_at) VALUES (?, ?, ?, ?)",
                (room, booking_ref, digest(code), expires_at),
            ).lastrowid
        return {"id": stay_id, "room": room, "expires_at": expires_at, "entry": f"/#room={code}"}

    def seed_demo(self, code):
        with self.connection() as db:
            previous = db.execute("SELECT 1 FROM stays WHERE code_hash = ?", (digest(code),)).fetchone()
        if previous is None:
            self.create_stay("305", "DEMO-BOOKING-305", 48, code)

    def exchange(self, code):
        if not code:
            return None
        clock = now()
        with self.connection(write=True) as db:
            stay = db.execute(
                "SELECT * FROM stays WHERE code_hash = ? AND ended_at IS NULL AND expires_at > ?",
                (digest(code), clock),
            ).fetchone()
            if stay is None:
                return None
            token = secrets.token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expires_at <= ?", (clock,))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(token), stay["id"], stay["expires_at"]))
        return token

    def close_session(self, token):
        if token:
            with self.connection(write=True) as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (digest(token),))

    def current_stay(self, db, token, required=False):
        stay = None
        if token:
            clock = now()
            stay = db.execute("""
                SELECT stays.* FROM sessions JOIN stays ON stays.id = sessions.stay_id
                WHERE sessions.token_hash = ? AND sessions.expires_at > ?
                  AND stays.expires_at > ? AND stays.ended_at IS NULL
            """, (digest(token), clock, clock)).fetchone()
        if required and stay is None:
            raise Problem(403, "请扫描有效的客房码后使用此功能")
        return stay

    def active_stays(self):
        with self.connection() as db:
            return db.execute(
                "SELECT count(*) FROM stays WHERE ended_at IS NULL AND expires_at > ?", (now(),)
            ).fetchone()[0]

    def list_stays(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""
                SELECT id, room, booking_ref, expires_at FROM stays
                WHERE ended_at IS NULL AND expires_at > ? ORDER BY id DESC
            """, (now(),))]

    def end_stay(self, stay_id):
        with self.connection(write=True) as db:
            updated = db.execute(
                "UPDATE stays SET ended_at = ? WHERE id = ? AND ended_at IS NULL", (now(), stay_id)
            ).rowcount
            if not updated:
                raise Problem(404, "未找到有效入住")
            db.execute("DELETE FROM sessions WHERE stay_id = ?", (stay_id,))

    def validate_request(self, data):
        service = text(data, "service", 20)
        if service not in CATALOG:
            raise Problem(400, "无效的服务项目")
        return service, integer(data, "quantity", 1, 10), text(data, "note", 200, optional=True)

    def add_request(self, db, stay, details, source, request_key, items=None):
        existing = db.execute(
            "SELECT * FROM requests WHERE stay_id = ? AND request_key = ?", (stay["id"], request_key)
        ).fetchone()
        if existing:
            if (existing["service"], existing["quantity"], existing["note"], existing["source"]) != (*details, source):
                raise Problem(409, "此提交标识已有对应请求")
            return self.request_view(db, existing, stay["room"])
        request_id = db.execute("""
            INSERT INTO requests (stay_id, service, quantity, note, source, request_key, stage)
            VALUES (?, ?, ?, ?, ?, ?, 0)
        """, (stay["id"], *details, source, request_key)).lastrowid
        if items:
            db.executemany("INSERT INTO request_items VALUES (?,?,?)",
                           [(request_id, item["service"], item["quantity"]) for item in items])
        db.execute("INSERT INTO request_events (request_id, stage, timestamp) VALUES (?, 0, ?)", (request_id, now()))
        record = db.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
        return self.request_view(db, record, stay["room"])

    def request_view(self, db, row, room):
        nodes = [
            {"stage": event["stage"], "label": STAGES[event["stage"]], "timestamp": event["timestamp"]}
            for event in db.execute(
                "SELECT stage, timestamp FROM request_events WHERE request_id = ? ORDER BY id", (row["id"],)
            )
        ]
        items = [dict(item) for item in db.execute(
            "SELECT service, quantity FROM request_items WHERE request_id=? ORDER BY rowid", (row["id"],)
        )] or [{"service": row["service"], "quantity": row["quantity"]}]
        return {
            "items": items,
            "summary": "、".join(f"{CATALOG[i['service']]} × {i['quantity']}" for i in items),
            **{key: row[key] for key in ("id", "service", "quantity", "note", "source", "stage", "team")},
            "title": CATALOG[row["service"]], "room": room, "nodes": nodes,
        }

    def list_requests(self, db, stay=None):
        records = db.execute("""
            SELECT requests.*, stays.room FROM requests JOIN stays ON stays.id = requests.stay_id
            WHERE (? IS NULL OR requests.stay_id = ?) ORDER BY requests.id DESC
        """, (stay, stay)).fetchall()
        return [self.request_view(db, row, row["room"]) for row in records]

    def advance_request(self, request_id, next_stage, team):
        with self.connection(write=True) as db:
            row = db.execute("""
                SELECT requests.*, stays.room FROM requests JOIN stays ON stays.id = requests.stay_id
                WHERE requests.id = ?
            """, (request_id,)).fetchone()
            if row is None:
                raise Problem(404, "未找到工单")
            if next_stage != row["stage"] + 1:
                raise Problem(409, "工单节点已变化，请刷新后重试")
            if next_stage == 1 and team not in TEAMS:
                raise Problem(400, "请选择处理部门")
            db.execute(
                "UPDATE requests SET stage = ?, team = ? WHERE id = ?",
                (next_stage, team if next_stage == 1 else row["team"], request_id),
            )
            db.execute(
                "INSERT INTO request_events (request_id, stage, timestamp) VALUES (?, ?, ?)",
                (request_id, next_stage, now()),
            )

    def add_feedback(self, db, stay, content):
        feedback_id = db.execute(
            "INSERT INTO feedback (stay_id, content, timestamp) VALUES (?, ?, ?)", (stay["id"], content, now())
        ).lastrowid
        return {"id": feedback_id}

    def list_feedback(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""
                SELECT feedback.id, stays.room, feedback.content, feedback.timestamp
                FROM feedback JOIN stays ON stays.id = feedback.stay_id ORDER BY feedback.id DESC
            """)]
