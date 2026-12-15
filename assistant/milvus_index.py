"""Optional dense index. Neo4j remains authoritative for visibility and active versions."""

from functools import cached_property
from hashlib import sha256
import os

from assistant.graph_store import GraphStoreError


class MilvusIndex:
    def __init__(self, hotel_id, revision, dimensions):
        identity = sha256(hotel_id.encode()).hexdigest()[:16]
        self.collection = f"hotel_{identity}_{revision}"
        self.dimensions = dimensions

    @cached_property
    def client(self):
        try:
            from pymilvus import MilvusClient
            return MilvusClient(uri=os.environ["HOTEL_MILVUS_URI"], token=os.getenv("HOTEL_MILVUS_TOKEN", ""),
                                timeout=5)
        except Exception:
            raise GraphStoreError("无法连接 Milvus，请检查可选依赖和实例。") from None

    def upsert(self, rows):
        try:
            client = self.client
            if not client.has_collection(self.collection, timeout=5):
                client.create_collection(
                    self.collection, dimension=self.dimensions, metric_type="COSINE", id_type="string",
                    max_length=512, primary_field_name="chunk_id", vector_field_name="vector",
                    enable_dynamic_field=True, consistency_level="Strong", timeout=15,
                )
            for start in range(0, len(rows), 128):
                client.upsert(self.collection, data=rows[start:start+128], timeout=10)
        except Exception:
            raise GraphStoreError("Milvus 索引更新失败，请检查集合权限及维度后重试。") from None

    def search(self, vector, visibility):
        if visibility not in ("public", "resident"):
            raise ValueError("invalid visibility")
        try:
            results = self.client.search(
                self.collection, data=[vector], anns_field="vector", limit=20,
                filter=f'visibility == "{visibility}"', timeout=4, consistency_level="Strong",
                search_params={"metric_type": "COSINE"},
            )
            # Milvus COSINE is in [-1,1]. Normalize to the Neo4j score range.
            return [{"id": row["id"], "score": (1 + float(row["distance"])) / 2} for row in results[0]]
        except Exception:
            raise GraphStoreError("Milvus 检索暂不可用。") from None
