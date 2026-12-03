"""Calibrate the retrieval relevance threshold on DEV data only (never the held-out test split).

Compares top-1 retrieval scores of dev tickets (all covered by the KB) with out-of-scope probes written for calibration
only (distinct from the test split's out-of-KB tickets). Run inside the API container:
  docker compose exec support-api python /app/evals_calibrate.py      (see README)
"""
from __future__ import annotations

import asyncio
import json
import statistics
from pathlib import Path

from qdrant_client import AsyncQdrantClient

from app.config import get_settings
from app.shared.embeddings import FastEmbedder
from app.tools.knowledge_search import KnowledgeBase

DEV = Path("/data/tickets/dev.jsonl")
OUT_OF_SCOPE_PROBES = [  # calibration only; not in dev or test
    ("Do you sponsor student hackathons?", "Our university club wants a sponsor for a weekend hackathon. Do you do that?"),
    ("Office address for a parcel", "What is the postal address of your headquarters? We want to send a thank-you gift."),
    ("Partnership proposal", "We are a marketing agency and would like to discuss a reseller partnership with your sales team."),
    ("Job application", "I'd like to apply for the backend engineer position, who should I send my CV to?"),
    ("Translation of the terms", "Is there a Portuguese version of your terms of service document?"),
    ("Carbon footprint", "Can you share your data centre carbon emissions report for our ESG audit?"),
    ("Conference talk", "Would someone from your team speak at our product conference in Lisbon next spring?"),
    ("Accessibility statement", "Do you publish a VPAT or accessibility conformance report?"),
]


async def main() -> None:
    s = get_settings()
    kb = KnowledgeBase(AsyncQdrantClient(url=s.qdrant_url), FastEmbedder(), s.kb_collection)
    dev = [json.loads(l) for l in DEV.read_text(encoding="utf-8").splitlines() if l.strip()]
    in_scope, in_hit = [], 0
    for t in dev:
        hits = await kb.search(f"{t['subject']}\n{t['body']}", top_k=4)
        in_scope.append(hits[0].score)
        in_hit += t["label"]["expected_doc"] in {h.doc_id for h in hits}
    oos = [(await kb.search(f"{a}\n{b}", top_k=1))[0].score for a, b in OUT_OF_SCOPE_PROBES]
    print(f"dev in-scope top-1: n={len(in_scope)} min={min(in_scope):.3f} p10={sorted(in_scope)[len(in_scope) // 10]:.3f} "
          f"median={statistics.median(in_scope):.3f}  (expected doc in top-4: {in_hit}/{len(dev)})")
    print(f"out-of-scope probes top-1: n={len(oos)} max={max(oos):.3f} median={statistics.median(oos):.3f} {sorted(round(x, 3) for x in oos)}")
    for th in (0.55, 0.6, 0.62, 0.65, 0.68, 0.7, 0.72):
        kept = sum(x >= th for x in in_scope)
        leaked = sum(x >= th for x in oos)
        print(f"threshold {th:.2f}: in-scope kept {kept}/{len(in_scope)}  out-of-scope passing {leaked}/{len(oos)}")


if __name__ == "__main__":
    asyncio.run(main())
