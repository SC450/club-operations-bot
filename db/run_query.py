"""Run a parameterised .sql file the same way the bot will.

The files in db/queries/ use psycopg's named placeholders (%(name)s). psql
cannot parse those -- it is not SQL, it is a Python-side substitution -- so
running them by hand needs a tiny wrapper. This is that wrapper.

    python -m db.run_query db/queries/generate_occurrences.sql horizon_days=60
    python -m db.run_query db/queries/todays_birthdays.sql club_tz=America/Los_Angeles
    python -m db.run_query db/queries/due_reminders.sql

Values are passed as strings; PostgreSQL casts them to the column type it
needs. Anything the query RETURNs is printed as a simple table.
"""

from __future__ import annotations

import os
import pathlib
import sys

import psycopg
from dotenv import load_dotenv


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)

    path = pathlib.Path(sys.argv[1])
    if not path.exists():
        sys.exit(f"No such file: {path}")

    # Remaining args are name=value pairs feeding the %(name)s placeholders.
    params: dict[str, str] = {}
    for arg in sys.argv[2:]:
        if "=" not in arg:
            sys.exit(f"Expected name=value, got: {arg}")
        name, _, value = arg.partition("=")
        params[name] = value

    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL is not set. Check your .env file.")

    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(path.read_text(), params or None)

        if cur.description:
            headers = [c.name for c in cur.description]
            rows = [[("" if v is None else str(v)) for v in r] for r in cur.fetchall()]
            widths = [
                max(len(h), *(len(r[i]) for r in rows)) if rows else len(h)
                for i, h in enumerate(headers)
            ]
            line = "  ".join(h.ljust(w) for h, w in zip(headers, widths))
            print(line)
            print("  ".join("-" * w for w in widths))
            for r in rows:
                print("  ".join(c.ljust(w) for c, w in zip(r, widths)))
            print(f"\n({len(rows)} rows)")
        else:
            print(f"{cur.rowcount} row(s) affected.")

        conn.commit()


if __name__ == "__main__":
    main()
