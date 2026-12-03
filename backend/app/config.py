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

    # ---------------------------------------------------------------- NEXUS
    nexus_demo_seed: bool = True                # seed the synthetic demo organizations on start when none exist
    nexus_dev_identities: bool = True           # GET /identities for the 'acting as' switcher (no SSO yet)
    nexus_min_score: float = 0.55               # IT troubleshooting KB relevance threshold (see evals/calibrate_threshold.py)
    approval_ttl_minutes: int = 30              # remediation approvals expire
    accept_sla_minutes: int = 15                # an engineer must accept an assignment within this time
    sweep_interval_s: float = 30.0              # background check for expired approvals / assignments
    technician_step_s: float = 4.0              # automatic simulation: seconds between technician steps
    metrics_retention_days: int = 30
    # assignment score S = 0.35K + 0.20A + 0.20W + 0.15H + 0.10C (factors 0-100); a ranking, not a probability
    match_weights: dict[str, float] = {"K": 0.35, "A": 0.20, "W": 0.20, "H": 0.15, "C": 0.10}
    # optional real read-only diagnostics of the Windows/Linux host (tools/host_probe); empty = disabled
    host_probe_url: str | None = None
    host_probe_token: SecretStr | None = None
    host_probe_timeout_s: float = 8.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
