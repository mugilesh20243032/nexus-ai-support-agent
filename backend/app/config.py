from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr

from .shared.settings import CommonSettings

ROOT = Path(__file__).resolve().parents[1]


class Settings(CommonSettings):
    app_name: str = "support-ops-agent"
    database_url: SecretStr = SecretStr("postgresql+psycopg://support_app:support-dev@localhost:5433/support")

    qdrant_url: str = "http://localhost:6335"
    kb_collection: str = "support_kb"
    kb_dir: Path = ROOT.parent / "data" / "knowledge_base"
    retrieval_top_k: int = 4
    # bge-small cosine; below this a chunk is not evidence. Calibrated on the DEV split only (evals/calibrate_threshold.py):
    # 0.65 kept 64/68 in-scope dev tickets and rejected 8/8 out-of-scope probes (0.45 let all probes through).
    retrieval_min_score: float = 0.65
    embedder: str = "fastembed"           # fastembed | hash (tests only)

    mcp_url: str = "http://support-mcp:8200/mcp"
    mcp_timeout_s: float = 15.0

    # deterministic safety policy
    escalate_categories: list[str] = ["outage", "security"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
