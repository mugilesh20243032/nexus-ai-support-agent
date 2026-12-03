"""Embeddings for retrieval. Default: fastembed BAAI/bge-small-en-v1.5 on CPU (keeps the GPU free for the LLM).
HashEmbedder is a deterministic offline stand-in for unit tests only."""
from __future__ import annotations

import hashlib
import math
import os
import re
from typing import Protocol


class Embedder(Protocol):
    dim: int
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FastEmbedder:
    def __init__(self, model: str = "BAAI/bge-small-en-v1.5", cache_dir: str | None = None):
        from fastembed import TextEmbedding
        self.name = model
        self._m = TextEmbedding(model_name=model, cache_dir=cache_dir or os.getenv("FASTEMBED_CACHE", "/models/fastembed"))
        self.dim = len(next(iter(self._m.embed(["dimension probe"]))))

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [list(map(float, v)) for v in self._m.embed(texts)]


class HashEmbedder:
    """Signed feature hashing of unigrams + bigrams. Lexical only; never used in production paths."""
    name = "hash-512"
    dim = 512

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            toks = re.findall(r"[a-z0-9]+", t.lower())
            v = [0.0] * self.dim
            for g in toks + [a + "_" + b for a, b in zip(toks, toks[1:], strict=False)]:
                h = int(hashlib.md5(g.encode()).hexdigest(), 16)
                v[h % self.dim] += 1.0 if (h >> 64) & 1 else -1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out
