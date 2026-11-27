"""Regression checks for provider vectors and permission-scoped retrieval."""

import json
import unittest
from io import BytesIO
from unittest.mock import Mock, patch

from assistant.embeddings import EmbeddingError, EmbeddingsClient
from assistant.graph_search import GraphSearch, fuse_rankings, lucene_phrase


class EmbeddingsTest(unittest.TestCase):
    def setUp(self):
        self.client = EmbeddingsClient(
            "https://sample.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
            "test-key", "test-model", 2,
        )

    @patch("assistant.embeddings.opener.open")
    def test_batch_order_follows_provider_indexes(self, open_request):
        body = {"data": [{"index": 1, "embedding": [0.2, 0.3]}, {"index": 0, "embedding": [0.5, 0.6]}]}
        open_request.return_value = BytesIO(json.dumps(body).encode())
        self.assertEqual(self.client.embed(["one", "two"]), [[0.5, 0.6], [0.2, 0.3]])
        request = open_request.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/embeddings"))
        self.assertEqual(json.loads(request.data)["model"], "test-model")

    @patch("assistant.embeddings.opener.open")
    def test_rejects_nonfinite_dimensions(self, open_request):
        open_request.return_value = BytesIO(b'{"data":[{"index":0,"embedding":[1,NaN]}]}')
        with self.assertRaisesRegex(EmbeddingError, "维度或数值"):
            self.client.embed(["fixture"])


class GraphSearchTest(unittest.TestCase):
    def test_fusion_deduplicates_across_and_within_rankings(self):
        found = fuse_rankings([
            [{"chunk_id": "a"}, {"chunk_id": "a"}, {"chunk_id": "b"}],
            [{"chunk_id": "b"}],
        ], limit=3)
        self.assertEqual([row["chunk_id"] for row in found], ["b", "a"])

    def test_visitor_only_queries_the_public_index(self):
        graph = Mock()
        graph.run.return_value = []
        embeddings = Mock(model="fixture", dimensions=2)
        search = GraphSearch(graph, embeddings, "demo-xian")
        search.retrieve('早餐" OR 住客', vector=False)
        query, params = graph.run.call_args.args
        self.assertIn("hotel_public_chunk_text", query)
        self.assertNotIn("hotel_resident_chunk_text", query)
        self.assertEqual(params["visibility"], "public")
        self.assertTrue(params["value"].startswith(lucene_phrase('早餐" OR 住客') + " OR "))
        embeddings.embed.assert_not_called()
