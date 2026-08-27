"""The birthday ETL: Google Sheets -> validation -> Postgres.

Design decision worth understanding, because the sheet forced it:

The spreadsheet has no Discord identifier -- only first names. So the sheet is
NOT the source of truth for who exists. Discord is. The sheet is the source of
truth for one fact about people who already exist: their birthday.

That means a row whose name matches nobody in `members` is a *reject*, not an
insert. Officers land in `members` via Discord; the sheet only fills in a
column. The rejects table then doubles as a worklist: "these seven people are
in the spreadsheet but not registered with the bot yet."

    .venv/bin/python -m bot.sync
"""

from __future__ import annotations

import asyncio
import logging

from bot import db, sheets

SOURCE = "google_sheets:birthdays"


async def sync_birthdays() -> dict:
    """Run one sync. Returns the counts, and never raises for one bad row."""
    run_id = await db.start_sync_run(SOURCE)
    read = upserted = rejected = 0

    async def reject(row: dict, reason: str) -> None:
        nonlocal rejected
        rejected += 1
        await db.record_reject(run_id, row["row_number"], row["raw"], reason)

    try:
        # gspread is blocking, and this may be called from the bot's event
        # loop. to_thread keeps a slow HTTP round trip from freezing the bot.
        rows = await asyncio.to_thread(sheets.fetch_birthday_rows)

        for row in rows:
            read += 1

            name = sheets.clean_name(row["name"])
            if not name:
                await reject(row, "name cell is empty")
                continue

            parsed = sheets.parse_birthday(row["birthday"])
            if parsed is None:
                await reject(row, f"unparseable birthday: {row['birthday']!r}")
                continue

            month, day = parsed

            member_ids = await db.member_ids_by_name(name)
            if not member_ids:
                await reject(row, f"no active member named {name!r}")
                continue
            if len(member_ids) > 1:
                await reject(row, f"{len(member_ids)} members named {name!r}; ambiguous")
                continue

            await db.set_birthday(member_ids[0], month, day)
            upserted += 1

        await db.finish_sync_run(run_id, "success", read, upserted, rejected)

    except Exception as exc:
        # A whole-run failure: bad credentials, network down, sheet deleted.
        # Individual bad rows never reach here -- they become rejects above.
        await db.finish_sync_run(run_id, "failed", read, upserted, rejected, str(exc))
        logging.exception("birthday sync failed")
        raise

    return {
        "run_id": run_id,
        "read": read,
        "upserted": upserted,
        "rejected": rejected,
    }


async def _main() -> None:
    await db.pool.open()
    try:
        result = await sync_birthdays()
        print(
            f"sync #{result['run_id']}: read {result['read']}, "
            f"updated {result['upserted']}, rejected {result['rejected']}"
        )
        if result["rejected"]:
            print("\nRejected rows:")
            bad = await db.fetch(
                """
                SELECT row_number, reason
                FROM sync_rejects
                WHERE sync_run_id = %(run_id)s
                ORDER BY row_number
                """,
                {"run_id": result["run_id"]},
            )
            for row_number, reason in bad:
                print(f"  sheet row {row_number}: {reason}")
    finally:
        await db.pool.close()


if __name__ == "__main__":
    asyncio.run(_main())
