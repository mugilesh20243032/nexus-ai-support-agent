"""Background housekeeping: approvals that expired while waiting, assignments not accepted within the SLA, metric retention.
Each pass is idempotent and safe to run on several schedules; tests call the functions directly."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select

from ..db.models import AgentRun, Approval
from ..db.nexus_models import DeviceMetric
from ..db.session import session_scope
from ..shared.logging import get_logger
from ..simulator import engine
from ..workforce import assignment as assignment_svc

log = get_logger("sweeper")


async def expire_approvals(nexus: Any, now: datetime | None = None) -> int:
    """Pending device-action approvals past their expiry are marked expired and their paused runs resume (and escalate)."""
    now = now or datetime.now(UTC)
    resumed = []
    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(Approval)
                    .where(Approval.status == "pending", Approval.plan_id.is_not(None), Approval.expires_at < now)
                    .with_for_update(skip_locked=True)
                )
            )
            .scalars()
            .all()
        )
        for a in rows:
            a.status, a.decided_by, a.decided_at = "expired", "system:expiry", now
            run = await s.get(AgentRun, a.run_id)
            if run and run.status == "waiting_approval":
                resumed.append(a.run_id)
    for run_id in resumed:
        await nexus.resume(run_id, {"decision": "expired", "approver": "system:expiry"})
    return len(resumed)


async def expire_assignments(settings: Any, now: datetime | None = None) -> int:
    async with session_scope() as s:
        return await assignment_svc.expire_overdue(s, settings.match_weights, settings.accept_sla_minutes, now)


async def prune_metrics(days: int) -> int:
    async with session_scope() as s:
        res = await s.execute(delete(DeviceMetric).where(DeviceMetric.collected_at < datetime.now(UTC) - timedelta(days=days)))
        return res.rowcount or 0  # type: ignore[attr-defined]


async def housekeeping_loop(nexus: Any, settings: Any) -> None:
    while True:
        await asyncio.sleep(settings.sweep_interval_s)
        try:
            await expire_approvals(nexus)
            await expire_assignments(settings)
            await prune_metrics(settings.metrics_retention_days)
        except Exception as e:  # keep the loop alive; the next pass retries
            log.warning("housekeeping_failed", error_type=type(e).__name__)


async def simulator_loop(tools: Any, settings: Any) -> None:
    while True:
        await asyncio.sleep(settings.technician_step_s)
        try:
            await engine.tick(tools)
        except Exception as e:
            log.warning("simulator_tick_failed", error_type=type(e).__name__)
