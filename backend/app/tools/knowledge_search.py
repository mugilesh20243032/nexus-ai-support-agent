"""Troubleshooting knowledge base in Qdrant: Markdown docs -> section chunks -> embeddings -> top-k search with sources."""
from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchAny, PointStruct, VectorParams

from ..schemas.agent import Evidence
from ..shared.embeddings import Embedder
from ..shared.errors import AppError
from ..shared.logging import get_logger

log = get_logger("kb")
_NS = uuid.UUID("6f4d1b1e-2d7a-4bb0-9b38-6a3f0f1b2c11")
MAX_CHUNK_CHARS = 1400


class RetrievalError(AppError):
    def __init__(self, message: str = "The knowledge base is unavailable right now."):
        super().__init__("retrieval_failed", message, 503)


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    text: str
    domain: str = "support"


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "section"


def chunk_markdown(doc_id: str, markdown: str, domain: str = "support") -> list[Chunk]:
    """One chunk per '## ' section (long sections split on paragraphs). The '# ' title is kept on every chunk."""
    title_m = re.search(r"^# (.+)$", markdown, re.M)
    title = title_m.group(1).strip() if title_m else doc_id
    parts = re.split(r"^## (.+)$", markdown, flags=re.M)
    sections: list[tuple[str, str]] = []
    intro = re.sub(r"^# .+$", "", parts[0], flags=re.M).strip()
    if intro:
        sections.append(("Overview", intro))
    for i in range(1, len(parts), 2):
        sections.append((parts[i].strip(), parts[i + 1].strip()))
    chunks: list[Chunk] = []
    for name, body in sections:
        if not body:
            continue
        paras, buf, n = [p for p in re.split(r"\n\s*\n", body) if p.strip()], "", 0
        for p in paras + [None]:  # type: ignore[list-item]
            if p is not None and len(buf) + len(p) < MAX_CHUNK_CHARS:
                buf = f"{buf}\n\n{p}" if buf else p
                continue
            if buf:
                cid = f"{doc_id}#{_slug(name)}" + (f"-{n}" if n else "")
                chunks.append(Chunk(cid, doc_id, title, name, buf.strip(), domain))
                n += 1
            buf = p or ""
    return chunks


def load_kb(kb_dir: Path) -> list[Chunk]:
    """Top-level docs are the customer-support KB (domain "support"); docs in a subfolder use the folder name as their domain
    (data/knowledge_base/it -> "it", the NEXUS IT runbooks). Each workflow searches only its own domain."""
    chunks: list[Chunk] = []
    for f in sorted(kb_dir.glob("*.md")):
        chunks += chunk_markdown(f.stem, f.read_text(encoding="utf-8"))
    for sub in sorted(p for p in kb_dir.iterdir() if p.is_dir()):
        for f in sorted(sub.glob("*.md")):
            chunks += chunk_markdown(f"{sub.name}-{f.stem}", f.read_text(encoding="utf-8"), domain=sub.name)
    return chunks


class KnowledgeBase:
    def __init__(self, client: AsyncQdrantClient, embedder: Embedder, collection: str):
        self.client, self.embedder, self.collection = client, embedder, collection

    async def ingest(self, chunks: list[Chunk]) -> dict:
        """Idempotent: deterministic point ids; points from removed/renamed chunks are deleted."""
        if not await self.client.collection_exists(self.collection):
            await self.client.create_collection(self.collection, vectors_config=VectorParams(size=self.embedder.dim, distance=Distance.COSINE))
        texts = [f"{c.title}. {c.section}. {c.text}" for c in chunks]
        vectors = await asyncio.to_thread(self.embedder.embed, texts)
        points = [PointStruct(id=str(uuid.uuid5(_NS, c.chunk_id)), vector=v,
                              payload={"chunk_id": c.chunk_id, "doc_id": c.doc_id, "title": c.title, "section": c.section, "domain": c.domain,
                                       "text": c.text, "sha": hashlib.sha1(c.text.encode()).hexdigest()[:12]})
                  for c, v in zip(chunks, vectors, strict=True)]
        if points:
            await self.client.upsert(self.collection, points=points)
        keep = {p.id for p in points}
        stale, offset = [], None
        while True:
            batch, offset = await self.client.scroll(self.collection, limit=256, offset=offset, with_payload=False)
            stale += [p.id for p in batch if str(p.id) not in keep]
            if offset is None:
                break
        if stale:
            await self.client.delete(self.collection, points_selector=stale)
        log.info("kb_ingested", chunks=len(points), removed=len(stale), docs=len({c.doc_id for c in chunks}))
        return {"chunks": len(points), "removed": len(stale)}

    async def search(self, query: str, top_k: int = 4, min_score: float = 0.0, doc_ids: list[str] | None = None,
                     domain: str | None = None) -> list[Evidence]:
        try:
            [vec] = await asyncio.to_thread(self.embedder.embed, [query])
            must: list[Any] = []
            if doc_ids:
                must.append(FieldCondition(key="doc_id", match=MatchAny(any=doc_ids)))
            if domain:
                must.append(FieldCondition(key="domain", match=MatchAny(any=[domain])))
            flt = Filter(must=must) if must else None
            res = await self.client.query_points(self.collection, query=vec, limit=top_k, with_payload=True, query_filter=flt)
        except Exception as e:
            log.warning("kb_search_failed", error_type=type(e).__name__)
            raise RetrievalError() from e
        out = []
        for p in res.points:
            if p.score < min_score or not p.payload:
                continue
            pl = p.payload
            out.append(Evidence(chunk_id=pl["chunk_id"], doc_id=pl["doc_id"], title=pl["title"], section=pl["section"],
                                text=pl["text"], score=round(float(p.score), 4)))
        return out

    async def count(self) -> int:
        if not await self.client.collection_exists(self.collection):
            return 0
        return (await self.client.count(self.collection, exact=True)).count
