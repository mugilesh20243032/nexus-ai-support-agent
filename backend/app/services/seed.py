"""Load the synthetic DEV tickets into an empty database (labels are not stored; the test split stays held out).

  python -m app.services.seed [path]     (default: /data/tickets/dev.jsonl)
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import func, select

from ..config import get_settings
from ..db.models import Ticket
from ..db.session import dispose, init_engine, session_scope
from . import audit


async def main(path: Path) -> None:
    lines = (await asyncio.to_thread(path.read_text, encoding="utf-8")).splitlines()
    s = get_settings()
    init_engine(s.database_url.get_secret_value(), pool_size=2)
    async with session_scope() as db:
        if (await db.execute(select(func.count()).select_from(Ticket))).scalar_one():
            print("tickets already present: skipping seed")
            await dispose()
            return
        n = 0
        for line in lines:
            if not line.strip():
                continue
            row = json.loads(line)
            t = Ticket(subject=row["subject"], body=row["body"], customer_email=row["customer_email"], channel=row["channel"])
            db.add(t)
            await db.flush()
            await audit.record(db, t.id, "created", "system:seed", {"source": "synthetic-dev"})
            n += 1
    await dispose()
    print(f"seeded {n} synthetic tickets from {path}")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/data/tickets/dev.jsonl")))
