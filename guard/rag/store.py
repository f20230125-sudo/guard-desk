"""A hybrid index in Qdrant's local mode (no server).

Each chunk gets two vectors: a dense one from Gemini's embedding model and a sparse
keyword one (term frequency over hashed tokens; Qdrant applies IDF at query time).
A query searches both and fuses the two rankings with reciprocal rank fusion. Exact
names (a function, a config key, a CVE id) are found by the keyword side even when the
dense side misses them; paraphrases are found by the dense side.

Without an embedding key the index still works, keyword-only.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import zlib
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from qdrant_client import QdrantClient, models

from .. import events
from ..config import LOCAL, settings

TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,40}|\d+(?:\.\d+)+")
SPLIT_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
HASH_SPACE = 2**20
EMBED_CACHE = LOCAL / "cache" / "embeddings"


@dataclass
class Chunk:
    id: str  # stable citation id, e.g. "adv:GHSA-xxxx#2" or "code:web/next.config.ts:1-30"
    kind: str  # advisory | fix_diff | changelog | code | config | kb
    title: str
    text: str
    locator: str  # URL or path:start-end, what a person follows to check it
    meta: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def tokens(text: str) -> list[str]:
    out = []
    for tok in TOKEN.findall(text):
        low = tok.lower()
        out.append(low)
        pieces = [p.lower() for p in SPLIT_CAMEL.split(tok.replace("_", " ")) for p in p.split() if p]
        if len(pieces) > 1:
            out.extend(pieces)
    return out


def sparse(text: str) -> models.SparseVector:
    tf = Counter(zlib.crc32(t.encode()) % HASH_SPACE for t in tokens(text))
    if not tf:
        return models.SparseVector(indices=[0], values=[0.0])
    idx = sorted(tf)
    return models.SparseVector(indices=idx, values=[1.0 + math.log(tf[i]) for i in idx])


# ---------- embeddings ----------


def _embed_cache_get(key: str) -> list[float] | None:
    p = EMBED_CACHE / f"{key}.json"
    return json.loads(p.read_text()) if p.exists() else None


def _embed_cache_put(key: str, vec: list[float]) -> None:
    try:
        EMBED_CACHE.mkdir(parents=True, exist_ok=True)
        (EMBED_CACHE / f"{key}.json").write_text(json.dumps(vec))
    except OSError:
        pass


_window: list[tuple[float, int]] = []  # (time, tokens) of recent embedding requests


def _throttle(n_texts: int, n_tokens: int) -> None:
    """Stay under the free tier: 100 texts and about 30,000 tokens a minute."""
    while True:
        now = time.time()
        _window[:] = [(t, k) for t, k in _window if now - t < 60]
        texts = len(_window)
        tokens = sum(k for _, k in _window)
        if texts + n_texts <= 95 and tokens + n_tokens <= 28_000:
            _window.extend((now, n_tokens // max(n_texts, 1)) for _ in range(n_texts))
            return
        oldest = min((t for t, _ in _window), default=now)
        time.sleep(max(1.0, 61 - (now - oldest)))


def embed(texts: list[str], task: str = "RETRIEVAL_DOCUMENT", model: str | None = None) -> list[list[float]] | None:
    """Dense vectors, cached by content. None when there is no key or the call fails."""
    s = settings()
    model = model or s.embed_model
    if not s.google_api_key or "embed_down" in s.faults:
        return None
    keys = [hashlib.sha256(f"{model}|{s.embed_dim}|{task}|{t}".encode()).hexdigest()[:32] for t in texts]
    out: list[list[float] | None] = [_embed_cache_get(k) for k in keys]
    missing = [i for i, v in enumerate(out) if v is None]
    if missing:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=s.google_api_key)
            step = 1 if model.endswith("embedding-2") else 40  # embedding-2 merges a list into one vector
            for start in range(0, len(missing), step):
                batch = missing[start : start + step]
                contents = [texts[i][:6000] for i in batch]
                _throttle(len(contents), sum(len(c) for c in contents) // 3)
                resp = client.models.embed_content(
                    model=model,
                    contents=contents,
                    config=types.EmbedContentConfig(task_type=task, output_dimensionality=s.embed_dim),
                )
                events.count("embed_requests", len(batch))
                for i, e in zip(batch, resp.embeddings, strict=True):
                    out[i] = list(e.values)
                    _embed_cache_put(keys[i], out[i])
        except Exception as exc:  # the index falls back to keywords; say so in the log
            events.emit(
                "tool", f"Embeddings unavailable ({type(exc).__name__}: {str(exc)[:80]}); searching by keywords only."
            )
            return None
    return out  # type: ignore[return-value]


# ---------- the index ----------


class Index:
    def __init__(
        self, name: str = "corpus", path: Path | None = None, embed_model: str | None = None, dense: bool = True
    ):
        self.name = name
        self.embed_model = embed_model
        self.want_dense = dense
        self.client = QdrantClient(path=str(path)) if path else QdrantClient(":memory:")
        self.dense = False
        self.chunks: dict[str, Chunk] = {}
        if self.client.collection_exists(name):
            self.dense = "dense" in (self.client.get_collection(name).config.params.vectors or {})
            for p in self.client.scroll(name, limit=100_000, with_payload=True)[0]:
                c = Chunk(**p.payload["chunk"])
                self.chunks[c.id] = c

    def _create(self, dim: int | None) -> None:
        vectors = {"dense": models.VectorParams(size=dim, distance=models.Distance.COSINE)} if dim else {}
        self.client.create_collection(
            self.name,
            vectors_config=vectors,
            sparse_vectors_config={"kw": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        self.dense = bool(dim)

    def add(self, chunks: list[Chunk]) -> int:
        chunks = [c for c in chunks if c.id not in self.chunks and c.text.strip()]
        if not chunks:
            return 0
        vecs = embed([f"{c.title}\n{c.text}" for c in chunks], model=self.embed_model) if self.want_dense else None
        if not self.client.collection_exists(self.name):
            self._create(len(vecs[0]) if vecs else None)
        points = []
        for i, c in enumerate(chunks):
            vector: dict = {"kw": sparse(f"{c.title}\n{c.text}")}
            if self.dense and vecs:
                vector["dense"] = vecs[i]
            elif self.dense:  # this batch could not be embedded; keep the collection consistent
                vector["dense"] = [0.0] * settings().embed_dim
            pid = int(hashlib.sha1(c.id.encode()).hexdigest()[:15], 16)
            points.append(models.PointStruct(id=pid, vector=vector, payload={"chunk": c.as_dict(), "kind": c.kind}))
            self.chunks[c.id] = c
        self.client.upsert(self.name, points)
        return len(points)

    def search(self, query: str, k: int = 6, kinds: list[str] | None = None) -> list[tuple[float, Chunk]]:
        if not self.chunks:
            return []
        flt = (
            models.Filter(must=[models.FieldCondition(key="kind", match=models.MatchAny(any=kinds))]) if kinds else None
        )
        prefetch = [models.Prefetch(query=sparse(query), using="kw", limit=k * 3, filter=flt)]
        qv = embed([query], task="RETRIEVAL_QUERY", model=self.embed_model) if self.dense else None
        if qv:
            prefetch.append(models.Prefetch(query=qv[0], using="dense", limit=k * 3, filter=flt))
        res = self.client.query_points(
            self.name, prefetch=prefetch, query=models.FusionQuery(fusion=models.Fusion.RRF), limit=k, with_payload=True
        )
        events.count("retrievals")
        return [(p.score, Chunk(**p.payload["chunk"])) for p in res.points]
