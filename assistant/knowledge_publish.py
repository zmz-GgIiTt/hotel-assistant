
"""Keep the staff knowledge draft, index job, and live version in SQLite."""

import re
import secrets
import sqlite3
from contextlib import contextmanager
from threading import Event, Thread

from assistant.embeddings import EmbeddingError
from assistant.graph_store import GraphStoreError
from assistant.knowledge import DEMO_ARTICLES
from backend.store import Problem, now


DEMO_DOCUMENTS = {
    "早餐时间和餐厅": "facilities",
    "退房时间": "front-desk",
    "住客 Wi-Fi": "resident-guide",
}
DEMO_CONTENT = {DEMO_DOCUMENTS[item[0]]: item for item in DEMO_ARTICLES if item[0] in DEMO_DOCUMENTS}
LEASE_SECONDS = 120
CHUNK_LIMIT = 500
DEMO_PUBLISHED_AT = 1795741200


def split_passages(content):
    passages = []
    current = ""
    for paragraph in re.split(r"(?<=[。！？])|\n", content):
        part = paragraph.strip()
        if not part:
            continue
        if current and len(current) + len(part) + 1 > CHUNK_LIMIT:
            passages.append(current)
            current = ""
        while len(part) > CHUNK_LIMIT:
            passages.append(part[:CHUNK_LIMIT])
            part = part[CHUNK_LIMIT:]
        current = f"{current}\n{part}" if current else part
    if current:
        passages.append(current)
    return passages


class KnowledgePublisher:
    def __init__(self, store, graph_search, demo):
        self.store = store
        self.graph = graph_search
        self.demo = demo
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS knowledge_catalog (
                    id INTEGER PRIMARY KEY CHECK(id = 1), publisher_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS knowledge_releases (
                    article_id INTEGER PRIMARY KEY REFERENCES knowledge(id),
                    latest_version INTEGER NOT NULL, live_version INTEGER,
                    fixture_document TEXT, withdrawn INTEGER NOT NULL DEFAULT 0,
                    public_blocked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS knowledge_versions (
                    article_id INTEGER NOT NULL REFERENCES knowledge(id), version INTEGER NOT NULL,
                    title TEXT NOT NULL, keywords TEXT NOT NULL, content TEXT NOT NULL,
                    visibility TEXT NOT NULL, updated_at INTEGER NOT NULL, status TEXT NOT NULL,
                    error TEXT NOT NULL DEFAULT '', attempt INTEGER NOT NULL DEFAULT 0,
                    lease_until INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(article_id, version)
                );
            """)
        with store.connection(write=True) as db:
            db.execute("INSERT OR IGNORE INTO knowledge_catalog VALUES (1, ?)", (secrets.token_hex(12),))
            self.publisher_id = db.execute("SELECT publisher_id FROM knowledge_catalog").fetchone()[0]
            missing = db.execute("""
                SELECT k.* FROM knowledge k
                LEFT JOIN knowledge_releases r ON r.article_id = k.id WHERE r.article_id IS NULL
            """).fetchall()
            for article in missing:
                self.record(db, article["id"], migrating=True)

    def record(self, db, article_id, *, migrating=False):
        article = db.execute("SELECT * FROM knowledge WHERE id = ?", (article_id,)).fetchone()
        release = db.execute(
            "SELECT * FROM knowledge_releases WHERE article_id = ?", (article_id,),
        ).fetchone()
        values = tuple(article[field] for field in ("title", "keywords", "content", "visibility", "updated_at"))
        if release is None:
            fixture = DEMO_DOCUMENTS.get(article["title"]) if self.demo and migrating else None
            status = "fixture" if fixture and values[:-1] == DEMO_CONTENT[fixture] else "pending"
            version = 2 if fixture and status != "fixture" else 1
            db.execute("""
                INSERT INTO knowledge_releases(article_id, latest_version, fixture_document)
                VALUES (?, ?, ?)
            """, (article_id, version, fixture))
        else:
            version = release["latest_version"] + 1
            db.execute("""
                UPDATE knowledge_releases SET latest_version = ? WHERE article_id = ?
            """, (version, article_id))
            db.execute("""
                UPDATE knowledge_versions SET status = 'superseded'
                WHERE article_id = ? AND version = ? AND status IN ('pending', 'indexing', 'failed')
            """, (article_id, release["latest_version"]))
            status = "pending"
        if self.graph is None:
            db.execute("UPDATE knowledge_releases SET withdrawn = 0 WHERE article_id = ?", (article_id,))
        if article["visibility"] == "guest":
            db.execute("UPDATE knowledge_releases SET public_blocked = 1 WHERE article_id = ?", (article_id,))
        db.execute("""
            INSERT INTO knowledge_versions(article_id, version, title, keywords, content,
                                           visibility, updated_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (article_id, version, *values, status))

    def articles(self, db):
        rows = db.execute("""
            SELECT k.*, r.latest_version AS version,
                   CASE WHEN r.withdrawn THEN NULL
                        WHEN r.fixture_document IS NOT NULL THEN COALESCE(r.live_version, 1)
                        ELSE r.live_version END AS published_version,
                   CASE WHEN r.withdrawn AND v.status NOT IN ('pending', 'indexing', 'failed') THEN 'withdrawn'
                        WHEN v.status = 'fixture' THEN 'published'
                        ELSE v.status END AS publication_status,
                   r.withdrawn, v.error AS index_error
            FROM knowledge k JOIN knowledge_releases r ON r.article_id = k.id
            JOIN knowledge_versions v ON v.article_id = r.article_id AND v.version = r.latest_version
            ORDER BY k.id DESC
        """)
        articles = [dict(row) for row in rows]
        if self.graph is None:
            for article in articles:
                article["publication_status"] = "withdrawn" if article["withdrawn"] else "local"
        return articles

    def change(self, article_id, action):
        with self.store.connection(write=True) as db:
            release = db.execute("SELECT * FROM knowledge_releases WHERE article_id = ?", (article_id,)).fetchone()
            if release is None:
                raise Problem(404, "未找到酒店资料")
            version = release["latest_version"]
            if action == "withdraw":
                db.execute("""
                    UPDATE knowledge_releases SET withdrawn = 1, live_version = NULL WHERE article_id = ?
                """, (article_id,))
                db.execute("""
                    UPDATE knowledge_versions SET status = 'superseded', error = ''
                    WHERE article_id = ? AND version = ? AND status IN ('pending', 'indexing', 'failed')
                """, (article_id, version))
            elif not db.execute("""
                UPDATE knowledge_versions SET status = 'pending', error = '', lease_until = 0
                WHERE article_id = ? AND version = ? AND status = 'failed'
            """, (article_id, version)).rowcount:
                raise Problem(409, "仅可重试最新的失败版本")

    def document_id(self, article_id):
        return f"staff-{self.publisher_id}-{article_id}"

    def scope(self, resident):
        with self.store.connection() as db:
            rows = db.execute("""
                SELECT r.*, k.visibility, v.visibility AS live_visibility
                FROM knowledge_releases r JOIN knowledge k ON k.id = r.article_id
                LEFT JOIN knowledge_versions v ON v.article_id = r.article_id AND v.version = r.live_version
                ORDER BY r.article_id
            """).fetchall()
        publications, replaced = [], []
        for row in rows:
            visible = not row["withdrawn"] and (
                resident or (row["visibility"] == "public" and not row["public_blocked"])
            )
            if row["fixture_document"] and (not visible or row["live_version"] is not None):
                replaced.append(row["fixture_document"])
            if visible and row["live_version"] is not None and (resident or row["live_visibility"] == "public"):
                publications.append(f'{self.document_id(row["article_id"])}:{row["live_version"]}')
        return {"publication_keys": publications, "replaced_documents": replaced}

    def fallback_articles(self, db, resident):
        if self.graph is None:
            return db.execute("""
                SELECT k.* FROM knowledge k JOIN knowledge_releases r ON r.article_id = k.id
                WHERE NOT r.withdrawn AND (k.visibility = 'public' OR ?) ORDER BY k.id
            """, (int(resident),)).fetchall()
        result = []
        for row in db.execute("""
            SELECT r.fixture_document, v.* FROM knowledge_releases r
            JOIN knowledge k ON k.id = r.article_id
            LEFT JOIN knowledge_versions v ON v.article_id = r.article_id AND v.version = r.live_version
            WHERE NOT r.withdrawn AND ((k.visibility = 'public' AND NOT r.public_blocked) OR ?)
            ORDER BY r.article_id
        """, (int(resident),)):
            if row["version"] is not None:
                if resident or row["visibility"] == "public":
                    result.append(row)
            elif row["fixture_document"]:
                fixture = DEMO_CONTENT[row["fixture_document"]]
                if resident or fixture[3] == "public":
                    result.append(dict(zip(("title", "keywords", "content", "visibility", "updated_at"),
                                           (*fixture, DEMO_PUBLISHED_AT))))
        return result

    def claim(self):
        with self.store.connection(write=True) as db:
            clock = now()
            row = db.execute("""
                SELECT v.* FROM knowledge_versions v JOIN knowledge_releases r ON r.article_id = v.article_id
                WHERE v.version = r.latest_version
                  AND (v.status = 'pending' OR (v.status = 'indexing' AND v.lease_until <= ?))
                ORDER BY v.updated_at, v.article_id LIMIT 1
            """, (clock,)).fetchone()
            if row is None:
                return None
            attempt = row["attempt"] + 1
            db.execute("""
                UPDATE knowledge_versions SET status = 'indexing', attempt = ?, lease_until = ?
                WHERE article_id = ? AND version = ?
            """, (attempt, clock + LEASE_SECONDS, row["article_id"], row["version"]))
            return {**dict(row), "attempt": attempt}

    def finish(self, job, error=""):
        article_id, version, attempt = (job[field] for field in ("article_id", "version", "attempt"))
        with self.store.connection(write=True) as db:
            updated = db.execute("""
                UPDATE knowledge_versions SET status = ?, error = ?, lease_until = 0
                WHERE article_id = ? AND version = ? AND attempt = ? AND status = 'indexing'
                AND EXISTS (SELECT 1 FROM knowledge_releases r WHERE r.article_id = ?
                            AND r.latest_version = ?)
            """, ("failed" if error else "published", error, article_id, version, attempt, article_id, version))
            if not updated.rowcount or error:
                return False
            db.execute("""
                UPDATE knowledge_releases SET live_version = ?, withdrawn = 0, public_blocked = 0
                WHERE article_id = ?
            """, (version, article_id))
            return True

    def publish_next(self):
        job = self.claim()
        if job is None:
            return False
        document_id = self.document_id(job["article_id"])
        try:
            self.graph.stage_publication(document_id, job, split_passages(job["content"]))
        except (EmbeddingError, GraphStoreError) as error:
            self.finish(job, str(error))
            return True
        if self.finish(job):
            try:
                self.graph.retire_publications(document_id, job["version"])
            except GraphStoreError:
                # SQLite already excludes these versions from evidence.
                pass
        return True

    def _work(self, stop):
        while not stop.is_set():
            try:
                if self.publish_next():
                    continue
            except sqlite3.OperationalError:
                # A busy database is retried on the next poll.
                pass
            stop.wait(1)

    @contextmanager
    def worker(self):
        if self.graph is None:
            yield
            return
        stop = Event()
        worker = Thread(target=self._work, args=(stop,), name="knowledge-index", daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join()
