"""Bailian text embeddings for the hotel knowledge graph."""

import json
import math
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class EmbeddingError(RuntimeError):
    """An embedding failure safe to show without provider response details."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = build_opener(NoRedirect())
MAX_BATCH = 10
MAX_RESPONSE_BYTES = 1_000_000


def is_bailian_base(value):
    try:
        uri = urlsplit(value)
    except ValueError:
        return False
    host = uri.hostname or ""
    allowed_host = host.endswith(".maas.aliyuncs.com") or host in {
        "dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com",
    }
    return (
        uri.scheme == "https" and allowed_host and uri.username is None and uri.password is None
        and not uri.query and not uri.fragment and uri.path.rstrip("/") == "/compatible-mode/v1"
    )


class EmbeddingsClient:
    def __init__(self, base_url, api_key, model, dimensions):
        self.url = base_url.rstrip("/") + "/embeddings"
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions

    @classmethod
    def from_environment(cls):
        if os.environ.get("HOTEL_EMBEDDING_PROVIDER") == "ollama":
            return LocalEmbeddings()
        base = os.environ.get("HOTEL_BAILIAN_BASE_URL", "").strip()
        key = os.environ.get("HOTEL_BAILIAN_API_KEY", "").strip()
        model = os.environ.get("HOTEL_EMBEDDING_MODEL", "").strip()
        dimension_value = os.environ.get("HOTEL_EMBEDDING_DIMENSIONS", "").strip()
        if not all((base, key, model, dimension_value)):
            raise EmbeddingError("请填写百炼地址、API Key、向量模型及维度。")
        try:
            dimensions = int(dimension_value)
        except ValueError:
            raise EmbeddingError("百炼地址或向量维度格式不正确。") from None
        if not is_bailian_base(base):
            raise EmbeddingError("请使用百炼工作空间的 HTTPS OpenAI 兼容基础地址。")
        if not 1 <= dimensions <= 4096:
            raise EmbeddingError("向量维度须在 Neo4j 索引支持的范围内。")
        return cls(base, key, model, dimensions)

    def embed(self, texts):
        if not 1 <= len(texts) <= MAX_BATCH or any(not isinstance(text, str) or not text.strip() for text in texts):
            raise EmbeddingError("每批向量化需要 1 至 10 条非空文本。")
        payload = {"model": self.model, "input": texts, "encoding_format": "float"}
        if self.dimensions != 1024:
            payload["dimensions"] = self.dimensions
        request = Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
        )
        try:
            with opener.open(request, timeout=15) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise EmbeddingError("向量响应超过大小限制。")
            data = json.loads(raw)
        except HTTPError as error:
            status = error.code
            with error:
                if status in (401, 403):
                    raise EmbeddingError("百炼认证失败，请核对工作空间与 API Key。") from None
                if status == 429:
                    raise EmbeddingError("百炼向量调用达到限流或配额。") from None
                raise EmbeddingError(f"百炼向量调用失败（HTTP {status}），请核对模型是否可用。") from None
        except (URLError, TimeoutError):
            raise EmbeddingError("百炼向量服务暂不可达。") from None
        except (ValueError, UnicodeError):
            raise EmbeddingError("百炼向量响应无法解析。") from None
        return self._vectors(data, len(texts))

    def _vectors(self, data, count):
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != count:
            raise EmbeddingError("返回的向量条数与请求不一致。")
        vectors = {}
        for item in items:
            index = item.get("index") if isinstance(item, dict) else None
            if type(index) is not int or not 0 <= index < count or index in vectors:
                raise EmbeddingError("返回的向量顺序有误。")
            vector = item.get("embedding")
            try:
                valid = isinstance(vector, list) and len(vector) == self.dimensions and all(
                    type(value) in (int, float) and math.isfinite(value) for value in vector
                )
            except OverflowError:
                valid = False
            if not valid:
                raise EmbeddingError("返回的向量维度或数值格式有误。")
            vectors[index] = vector
        return [vectors[index] for index in range(count)]


class LocalEmbeddings(EmbeddingsClient):
    """Local Ollama adapter. Bound to loopback and a separate index revision."""

    def __init__(self):
        self.url = "http://127.0.0.1:11434/api/embed"
        self.model = "ollama/bge-m3"
        self.dimensions = 1024

    def embed(self, texts):
        import httpx
        if not 1 <= len(texts) <= MAX_BATCH or any(not isinstance(t, str) or not t.strip() for t in texts):
            raise EmbeddingError("每批向量化需要 1 至 10 条非空文本。")
        try:
            response = httpx.post(self.url, timeout=20, trust_env=False,
                                  json={"model": "bge-m3", "input": texts, "truncate": False})
            response.raise_for_status()
            vectors = response.json()["embeddings"]
            if not isinstance(vectors, list):
                raise ValueError()
            data = {"data": [{"index": i, "embedding": v} for i, v in enumerate(vectors)]}
            return self._vectors(data, len(texts))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, EmbeddingError):
            raise EmbeddingError("本机 Ollama BGE-M3 向量不可用。") from None
