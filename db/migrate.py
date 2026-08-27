"""Minimal forward-only migration runner.

Applies every .sql file in db/migrations/ in filename order, exactly once,
each inside its own transaction. Applied versions are recorded in the
schema_migrations table, so re-running this is safe and idempotent.

    python -m db.migrate          # apply pending migrations
    python -m db.migrate --status # show what is applied and what is pending

Migration files must NOT contain their own BEGIN/COMMIT: this runner opens the
transaction, and a COMMIT inside the file would close it out from under the
savepoint psycopg uses, failing with "savepoint _pg3_1 does not exist".

Why not Alembic? Alembic is built around an ORM's model objects. You are
writing raw SQL on purpose -- this is ~60 lines, you can read all of it, and
the migrations stay plain .sql files you can also paste straight into psql.
"""

from __future__ import annotations

import os
import pathlib
import sys

import psycopg
from dotenv import load_dotenv

MIGRATIONS_DIR = pathlib.Path(__file__).parent / "migrations"

CREATE_TRACKING_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def database_url() -> str:
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set. Copy .env.example to .env first.")
    return url


def applied_versions(conn: psycopg.Connection) -> set[str]:
    conn.execute(CREATE_TRACKING_TABLE)
    conn.commit()
    with conn.execute("SELECT version FROM schema_migrations") as cur:
        return {row[0] for row in cur}


def main() -> None:
    show_status = "--status" in sys.argv

    with psycopg.connect(database_url()) as conn:
        done = applied_versions(conn)
        files = sorted(MIGRATIONS_DIR.glob("*.sql"))

        if show_status:
            for path in files:
                mark = "applied" if path.stem in done else "PENDING"
                print(f"  [{mark:>7}] {path.name}")
            return

        pending = [p for p in files if p.stem not in done]
        if not pending:
            print("Nothing to do -- database is up to date.")
            return

        for path in pending:
            print(f"Applying {path.name} ...", end=" ", flush=True)
            # Each migration is one transaction: it either lands completely or
            # not at all, and the version row commits with it.
            with conn.transaction():
                conn.execute(path.read_text())
                conn.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s)",
                    (path.stem,),
                )
            print("ok")

        print(f"Applied {len(pending)} migration(s).")


if __name__ == "__main__":
    main()
