"""Build the active Neo4j text indexes and search their permitted candidates."""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from neo4j import RoutingControl

from assistant.embeddings import MAX_BATCH, EmbeddingError, EmbeddingsClient
from assistant.graph_store import DEMO_HOTEL_ID, GraphStore, GraphStoreError, publication_parameters
from assistant.knowledge import matching_score
from assistant.milvus_index import MilvusIndex
from backend.config import load_local_config


LABELS = {"public": "PublicChunk", "resident": "ResidentChunk"}
MIN_VECTOR_SCORE = 0.80
SCOPE = """
    MATCH (document:Document {hotel_id: $hotel_id, active: true})-[:HAS_CHUNK]->(chunk:Chunk)
    WHERE chunk.hotel_id = $hotel_id AND chunk.visibility = document.visibility
"""
RESULT = """
    MATCH (document:Document {hotel_id: $hotel_id, active: true})-[:HAS_CHUNK]->(chunk)
    WHERE chunk.hotel_id = $hotel_id AND chunk.visibility = $visibility
      AND document.visibility = $visibility
      AND ((document[$publication_key_property] IS NULL AND NOT document.document_id IN $replaced_documents)
           OR document[$publication_key_property] IN $publication_keys)
    RETURN chunk.chunk_id AS chunk_id, chunk.title AS title, chunk.content AS content,
           chunk.visibility AS visibility, document.document_id AS document_id,
           document.title AS document, document.version AS version,
           document.published_at.epochSeconds AS updated_at, chunk.aliases AS aliases, score
    ORDER BY score DESC, chunk_id
"""


def fuse_rankings(rankings, limit):
    scores = {}
    candidates = {}
    for results in rankings:
        seen = set()
        for rank, row in enumerate(results, start=1):
            chunk_id = row["chunk_id"]
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            candidates.setdefault(chunk_id, dict(row))
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (60 + rank)
    ordered = sorted(scores, key=lambda key: (-scores[key], key))
    return [{**candidates[key], "score": scores[key]} for key in ordered[:limit]]


def lucene_phrase(text):
    # Treat punctuation and reserved operators in the user message as literal text.
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def lexical_query(question):
    terms = []
    for word in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9]+", question):
        if "\u4e00" <= word[0] <= "\u9fff":
            terms.extend(word[index:index + 2] for index in range(len(word) - 1))
        elif len(word) > 1:
            terms.append(word)
    terms = list(dict.fromkeys([question, *terms]))[:25]
    return " OR ".join(lucene_phrase(term) for term in terms)


class GraphSearch:
    def __init__(self, store, embeddings, hotel_id):
        self.store = store
        self.embeddings = embeddings
        self.hotel_id = hotel_id
        self.revision = None
        self.property = None
        self.milvus = None
        if embeddings:
            signature = f"{embeddings.model}\0{embeddings.dimensions}".encode("utf-8")
            self.revision = hashlib.sha256(signature).hexdigest()[:16]
            self.property = f"embedding_{self.revision}"
            if os.environ.get("HOTEL_MILVUS_URI"):
                self.milvus = MilvusIndex(hotel_id, self.revision, embeddings.dimensions)

    def _index_name(self, visibility, *, vector):
        if vector:
            return f"hotel_{visibility}_chunk_vector_{self.revision}"
        return f"hotel_{visibility}_chunk_text"

    def _write(self, query, parameters=None):
        return self.store.run(query, parameters, routing=RoutingControl.WRITE)

    def _pending(self):
        return self.store.run(
            SCOPE + """
            AND chunk[$property] IS NULL
            RETURN DISTINCT chunk.chunk_id AS chunk_id, chunk.content AS content
            ORDER BY chunk_id
            """,
            {"hotel_id": self.hotel_id, "property": self.property},
        )

    def _build_indexes(self):
        indexes = []
        for visibility, label in LABELS.items():
            self._write(
                SCOPE + f" AND chunk.visibility = $visibility SET chunk:{label}",
                {"hotel_id": self.hotel_id, "visibility": visibility},
            )
            lexical_index = self._index_name(visibility, vector=False)
            self._write(f"""
                CREATE FULLTEXT INDEX {lexical_index} IF NOT EXISTS
                FOR (chunk:{label}) ON EACH [chunk.title, chunk.aliases, chunk.content]
                OPTIONS {{indexConfig: {{`fulltext.analyzer`: "cjk"}}}}
            """)
            vector_index = self._index_name(visibility, vector=True)
            self._write(
                f"""
                CREATE VECTOR INDEX {vector_index} IF NOT EXISTS
                FOR (chunk:{label}) ON chunk.{self.property} WITH [chunk.hotel_id]
                OPTIONS {{indexConfig: {{`vector.dimensions`: $dimensions,
                                        `vector.similarity_function`: "cosine"}}}}
                """,
                {"dimensions": self.embeddings.dimensions},
            )
            indexes.extend((lexical_index, vector_index))
        for name in indexes:
            self.store.run("CALL db.awaitIndex($name, 20)", {"name": name})
        return indexes

    def build(self):
        pending = self._pending()
        for start in range(0, len(pending), MAX_BATCH):
            batch = pending[start:start + MAX_BATCH]
            vectors = self.embeddings.embed([row["content"] for row in batch])
            rows = [{"id": row["chunk_id"], "content": row["content"], "vector": vector}
                    for row, vector in zip(batch, vectors, strict=True)]
            result = self._write(
                "UNWIND $rows AS row\n" + SCOPE + """
                AND chunk.chunk_id = row.id AND chunk.content = row.content
                SET chunk[$property] = row.vector
                RETURN count(DISTINCT chunk) AS updated
                """,
                {"hotel_id": self.hotel_id, "property": self.property, "rows": rows},
            )
            if result[0]["updated"] != len(rows):
                raise GraphStoreError("资料在索引期间发生变化，请重新运行索引。")
        indexes = self._build_indexes()
        if self.milvus:
            chunks = self.store.run(SCOPE + """
                AND chunk[$property] IS NOT NULL
                RETURN chunk.chunk_id AS chunk_id, chunk.visibility AS visibility,
                       chunk[$property] AS vector
                """, {"hotel_id": self.hotel_id, "property": self.property})
            self.milvus.upsert([dict(row) for row in chunks])
            indexes.append(self.milvus.collection)
        activated = self._write(
            SCOPE + """
            WITH count(DISTINCT chunk) AS total,
                 count(DISTINCT CASE WHEN chunk[$property] IS NOT NULL THEN chunk END) AS indexed
            WHERE total > 0 AND total = indexed
            MATCH (hotel:Hotel {hotel_id: $hotel_id})
            SET hotel.embedding_revision = $revision, hotel.embedding_model = $model,
                hotel.embedding_dimensions = $dimensions
            RETURN total
            """,
            {"hotel_id": self.hotel_id, "property": self.property, "revision": self.revision,
             "model": self.embeddings.model, "dimensions": self.embeddings.dimensions},
        )
        if not activated:
            raise GraphStoreError("没有可用资料，或部分资料未完成向量化。")
        return {"embedded": len(pending), "total": activated[0]["total"], "indexes_online": indexes}

    def _search_index(self, visibility, value, *, vector, scope=None):
        index_name = self._index_name(visibility, vector=vector)
        index_type = "VECTOR" if vector else "FULLTEXT"
        indexed_scope = " WHERE chunk.hotel_id = $hotel_id" if vector else ""
        return self.store.run(
            f"""
            CYPHER 25
            MATCH (chunk)
            SEARCH chunk IN ({index_type} INDEX {index_name} FOR $value{indexed_scope} LIMIT 20)
            SCORE AS score
            """ + RESULT,
            {"value": value, "visibility": visibility, "hotel_id": self.hotel_id, **publication_parameters(scope)},
        )

    def _require_embedding_revision(self):
        if not self.embeddings:
            raise EmbeddingError("向量客户端未配置。")
        active = self.store.run(
            "MATCH (hotel:Hotel {hotel_id: $hotel_id}) RETURN hotel.embedding_revision AS revision",
            {"hotel_id": self.hotel_id},
        )
        if not active or active[0]["revision"] != self.revision:
            raise GraphStoreError("当前向量模型尚未完成索引，请先执行索引命令。")
    def stage_publication(self, document_id, article, passages):
        self._require_embedding_revision()
        visibility = "resident" if article["visibility"] == "guest" else "public"
        label = LABELS[visibility]
        version = article["version"]
        rows = []
        for start in range(0, len(passages), MAX_BATCH):
            batch = passages[start:start + MAX_BATCH]
            vectors = self.embeddings.embed(batch)
            for index, (content, vector) in enumerate(zip(batch, vectors, strict=True), start=start + 1):
                rows.append({
                    "id": f"{document_id}:{version}:{index}", "position": index,
                    "content": content, "vector": vector,
                })
        records = self._write(f"""
            MATCH (hotel:Hotel {{hotel_id: $hotel_id, embedding_revision: $revision}})
            MERGE (document:Document {{
                hotel_id: hotel.hotel_id, document_id: $document_id, version: $version
            }})
            SET document.title = $title, document.visibility = $visibility, document.active = true,
                document.publication_key = $publication_key,
                document.published_at = datetime({{epochSeconds: $updated_at}})
            WITH document
            UNWIND $rows AS row
            MERGE (chunk:Chunk {{hotel_id: $hotel_id, chunk_id: row.id}})
            SET chunk:{label}, chunk.title = $title, chunk.aliases = $aliases,
                chunk.visibility = $visibility, chunk.content = row.content,
                chunk.position = row.position, chunk.{self.property} = row.vector
            MERGE (document)-[:HAS_CHUNK]->(chunk)
            RETURN count(chunk) AS indexed
            """, {
                "hotel_id": self.hotel_id, "revision": self.revision, "document_id": document_id,
                "version": version, "title": article["title"], "visibility": visibility,
                "publication_key": f"{document_id}:{version}", "updated_at": article["updated_at"],
                "aliases": article["keywords"].split(), "rows": rows,
            })
        if not records or records[0]["indexed"] != len(rows):
            raise GraphStoreError("索引模型在发布期间已切换，请重试。")
        if self.milvus:
            self.milvus.upsert([{"chunk_id": row["id"], "visibility": visibility,
                                 "vector": row["vector"]} for row in rows])
        for vector in (False, True):
            self.store.run("CALL db.awaitIndex($name, 20)", {"name": self._index_name(visibility, vector=vector)})

    def retire_publications(self, document_id, version):
        self._write("""
            MATCH (document:Document {hotel_id: $hotel_id, document_id: $document_id})-[:HAS_CHUNK]->(chunk:Chunk)
            WHERE document.version < $version
            SET document.active = false
            REMOVE chunk:PublicChunk:ResidentChunk
            """, {"hotel_id": self.hotel_id, "document_id": document_id, "version": version})

    def vector_candidates(self, role, embedding, scope):
        if self.milvus:
            try:
                hits = self.milvus.search(embedding, role)
            except GraphStoreError:
                hits = []
            if hits:
                rows = self.store.run("""
                    UNWIND $hits AS hit
                    MATCH (chunk:Chunk {hotel_id: $hotel_id, chunk_id: hit.id})
                    WITH chunk, hit.score AS score
                    """ + RESULT, {"hits": hits, "hotel_id": self.hotel_id, "visibility": role,
                                   **publication_parameters(scope)})
                if rows:
                    return rows
        return self._search_index(role, embedding, vector=True, scope=scope)

    def _vector_rankings(self, question, roles, scope=None):
        self._require_embedding_revision()
        embedding = self.embeddings.embed([question])[0]
        return [
            [row for row in self.vector_candidates(role, embedding, scope)
             if row["score"] >= MIN_VECTOR_SCORE]
            for role in roles
        ]

    def retrieve(self, question, *, resident=False, vector=True, allow_lexical_only=False, limit=6, scope=None):
        question = question.strip()
        if not question:
            return []
        roles = ["public", "resident"] if resident else ["public"]
        query = lexical_query(question)
        ranked = [
            [row for row in self._search_index(role, query, vector=False, scope=scope)
             if matching_score(question, row["title"], row["aliases"] or [])]
            for role in roles
        ]
        if vector:
            try:
                ranked.extend(self._vector_rankings(question, roles, scope))
            except (EmbeddingError, GraphStoreError):
                if not allow_lexical_only:
                    raise
        return fuse_rankings(ranked, limit)


def main():
    parser = argparse.ArgumentParser(description="演示图谱向量与全文检索")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--index-demo", action="store_true")
    actions.add_argument("--search", metavar="TEXT")
    parser.add_argument("--resident", action="store_true")
    parser.add_argument("--lexical-only", action="store_true")
    args = parser.parse_args()
    load_local_config(Path(__file__).resolve().parents[1] / ".env")
    try:
        embeddings = EmbeddingsClient.from_environment()
        with GraphStore.from_environment() as store:
            search = GraphSearch(store, embeddings, DEMO_HOTEL_ID)
            if args.index_demo:
                result = search.build()
            else:
                result = search.retrieve(args.search, resident=args.resident, vector=not args.lexical_only)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (EmbeddingError, GraphStoreError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
