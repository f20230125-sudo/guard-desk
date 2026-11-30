"""Spike 2: hybrid retrieval in Qdrant local mode (no server, no local model).

Dense vectors come from Gemini's embedding API, sparse vectors from a small BM25-style
term weighting computed here, and the two are fused with reciprocal rank fusion.
"""

from __future__ import annotations

import math
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

from google import genai
from google.genai import types
from qdrant_client import QdrantClient, models

DOCS = [
    ("advisory", "GHSA-2464-fhr4-w9xw: Unauthenticated remote code execution in the Next.js Image Optimization API when SVG files are served and dangerouslyAllowSVG is enabled. Patched in 16.4.1."),
    ("config", "web/next.config.ts: export default { output: 'export', images: { unoptimized: true } }"),
    ("code", "web/src/app/page.tsx: import Image from 'next/image'; <Image src='/logo.svg' width={32} height={32} alt='' />"),
    ("cwe", "CWE-1395: Dependency on Vulnerable Third-Party Component. The product has a dependency on a third-party component that contains one or more known vulnerabilities."),
    ("changelog", "next 16.4.1 release notes: security fix for image optimizer SVG handling; no breaking changes."),
    ("code", "pipeline/footnote/bm25.py: def score(query, doc): return sum(idf[t] * tf for t in query)"),
]
TOKEN = re.compile(r"[a-z0-9_]+")


def load_key() -> None:
    for line in Path("D:/claude-workspace/backroom/.env").read_text(encoding="utf-8").splitlines():
        if line.startswith("GEMINI_API_KEY="):
            os.environ["GOOGLE_API_KEY"] = line.split("=", 1)[1].strip().strip('"')


def sparse(text: str, vocab: dict[str, int]) -> models.SparseVector:
    tf = Counter(TOKEN.findall(text.lower()))
    idx, val = [], []
    for term, count in tf.items():
        idx.append(vocab.setdefault(term, len(vocab)))
        val.append(1.0 + math.log(count))  # Qdrant applies IDF (Modifier.IDF) at query time
    return models.SparseVector(indices=idx, values=val)


def main() -> None:
    load_key()
    client = genai.Client()
    t0 = time.time()
    emb = client.models.embed_content(
        model="gemini-embedding-001",
        contents=[d[1] for d in DOCS],
        config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT", output_dimensionality=768),
    )
    vecs = [e.values for e in emb.embeddings]
    print(f"embedded {len(vecs)} docs, dim {len(vecs[0])}, {time.time() - t0:.1f} s")

    q = QdrantClient(":memory:")
    q.create_collection(
        "kb",
        vectors_config={"dense": models.VectorParams(size=len(vecs[0]), distance=models.Distance.COSINE)},
        sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
    )
    vocab: dict[str, int] = {}
    q.upsert(
        "kb",
        [
            models.PointStruct(id=i, vector={"dense": v, "bm25": sparse(d[1], vocab)}, payload={"kind": d[0], "text": d[1]})
            for i, (d, v) in enumerate(zip(DOCS, vecs))
        ],
    )

    query = sys.argv[1] if len(sys.argv) > 1 else "does the project serve SVGs through the next/image optimizer?"
    qv = client.models.embed_content(
        model="gemini-embedding-001", contents=[query],
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY", output_dimensionality=768),
    ).embeddings[0].values
    res = q.query_points(
        "kb",
        prefetch=[
            models.Prefetch(query=qv, using="dense", limit=5),
            models.Prefetch(query=sparse(query, vocab), using="bm25", limit=5),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        limit=4,
        query_filter=models.Filter(must_not=[models.FieldCondition(key="kind", match=models.MatchValue(value="cwe"))]),
    )
    for p in res.points:
        print(f"{p.score:.3f} [{p.payload['kind']}] {p.payload['text'][:90]}")


if __name__ == "__main__":
    main()
