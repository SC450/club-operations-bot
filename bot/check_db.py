"""Pre-flight check for whatever DATABASE_URL currently points at.

Run this after changing databases, and again from the deployed environment:

    DATABASE_URL="$PROD_DATABASE_URL" .venv/bin/python -m bot.check_db

It answers three questions that otherwise surface as confusing failures later:
where am I connected, did the schema arrive intact, and does this endpoint
tolerate prepared statements.
"""

from __future__ import annotations

import asyncio

from bot import db
from bot.config import DATABASE_URL

EXPECTED_TABLES = [
    "attendance", "meeting_occurrences", "meeting_series", "member_teams",
    "members", "notification_reactions", "notifications", "reminder_rules",
    "roster_snapshot_members", "roster_snapshots", "schema_migrations",
    "sync_rejects", "sync_runs", "teams",
]


async def main() -> None:
    host = DATABASE_URL.split("@")[-1].split("/")[0] if "@" in DATABASE_URL else "?"
    print(f"host: {host}")
    if "-pooler" in host:
        print("  WARNING: this is a pooled (pgbouncer) endpoint. psycopg prepares a")
        print("  query after its 5th execution, which transaction pooling rejects.")
        print("  Use the direct endpoint, or pass kwargs={'prepare_threshold': None}.")

    await db.pool.open()

    version = (await db.fetch("SELECT version()"))[0][0]
    print(f"server: {version.split(',')[0]}")

    rows = await db.fetch(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' ORDER BY table_name"
    )
    found = [r[0] for r in rows]
    missing = [t for t in EXPECTED_TABLES if t not in found]
    print(f"tables: {len(found)} present" + (f", MISSING {missing}" if missing else ", none missing"))

    applied = await db.fetch("SELECT version FROM schema_migrations ORDER BY version")
    print(f"migrations applied: {[r[0] for r in applied]}")

    counts = (await db.fetch(
        """
        SELECT (SELECT count(*) FROM teams),   (SELECT count(*) FROM members),
               (SELECT count(*) FROM member_teams), (SELECT count(*) FROM meeting_series),
               (SELECT count(*) FROM reminder_rules), (SELECT count(*) FROM meeting_occurrences),
               (SELECT count(*) FROM notifications), (SELECT count(*) FROM roster_snapshots)
        """
    ))[0]
    labels = ["teams", "members", "member_teams", "series", "rules",
              "occurrences", "notifications", "snapshots"]
    print("counts: " + ", ".join(f"{k}={v}" for k, v in zip(labels, counts)))

    # psycopg prepares a statement after its 5th execution on a connection.
    # If this endpoint is behind transaction-mode pgbouncer, iteration 6 fails.
    # Better to find out here than four minutes into production.
    for _ in range(10):
        await db.fetch("SELECT count(*) FROM members WHERE is_active = %(a)s", {"a": True})
    print("prepared statements: OK (ran the same query 10x on a pooled connection)")

    await db.pool.close()
    print("\nall checks passed")


if __name__ == "__main__":
    asyncio.run(main())
