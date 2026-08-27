# Imports
from pathlib import Path
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from bot.config import CLUB_TIMEZONE, DATABASE_URL

# Create a connection pool to database
pool = AsyncConnectionPool(DATABASE_URL, open=False, min_size=1, max_size=5)

# Resolved from this file's location
QUERIES_DIR = Path(__file__).resolve().parent.parent / "db" / "queries"

def read_sql_file(name: str) -> str:
    """Load a .sql file from db/queries/ by name, e.g. "due_reminders.sql"."""
    return (QUERIES_DIR / name).read_text()

async def fetch(sql: str, params: dict | None = None) -> list[tuple]:
    """Run a query and return rows as plain tuples. Good for 1-3 columns."""
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(sql, params)  # type: ignore[arg-type]
        return await cur.fetchall()

async def fetch_dicts(sql: str, params: dict | None = None) -> list[dict]:
    """Run a query and return each row as a dict keyed by column name.

    Use this when a query returns a lot of columns. due_reminders.sql returns
    11, and row["discord_channel_id"] is much harder to get wrong than row[6].
    """
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(sql, params)  # type: ignore[arg-type]
        return await cur.fetchall()

async def execute(sql: str, params: dict | None = None) -> None:
    """Run a statement that returns no rows (an UPDATE without RETURNING).

    Separate from fetch() because calling fetchall() on a statement that
    produced no result set raises ProgrammingError.
    """
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(sql, params)  # type: ignore[arg-type]

async def upcoming_meetings(limit: int = 3) -> list[tuple]:
    """The next few scheduled meetings, soonest first."""
    return await fetch(
        """
        SELECT title, starts_at
        FROM meeting_occurrences
        WHERE starts_at > now()
          AND status = 'scheduled'
        ORDER BY starts_at
        LIMIT %(limit)s
        """,
        {"limit": limit},
    )

async def due_reminders() -> list[dict]:
    """Reminders whose send window has opened and that have not gone out yet."""
    return await fetch_dicts(read_sql_file("due_reminders.sql"))

async def claim_reminder(
    occurrence_id: int,
    team_id: int,
    lead_time_minutes: int,
    delivery: str,
    discord_channel_id: int | None = None,
    member_id: int | None = None,
) -> int | None:
    """Reserve the right to send one reminder.

    Returns the new notification id if the claim succeeded, or None if this
    exact reminder was already claimed -- which is your signal to skip it.

    `delivery` is 'channel' or 'dm'. A DM claim must pass member_id: it is part
    of the unique index, so it is what makes "once per person" mean anything.
    A channel claim leaves it None, and NULLS NOT DISTINCT makes two NULLs
    collide, which is what makes "once per channel" work.

    Written as status='pending' on purpose: the row exists before the message
    is sent, so a crash leaves visible evidence instead of a silent re-send.
    """
    rows = await fetch(
        """
        INSERT INTO notifications
            (kind, delivery, occurrence_id, team_id,
             lead_time_minutes, discord_channel_id, member_id, status)
        VALUES
            ('meeting_reminder', %(delivery)s, %(occurrence_id)s, %(team_id)s,
             %(lead_time_minutes)s, %(discord_channel_id)s, %(member_id)s, 'pending')
        -- Bare ON CONFLICT: no target, so it absorbs a violation of ANY
        -- constraint on this table -- here, notifications_reminder_once.
        ON CONFLICT DO NOTHING
        RETURNING id
        """,
        {
            "delivery": delivery,
            "occurrence_id": occurrence_id,
            "team_id": team_id,
            "lead_time_minutes": lead_time_minutes,
            "discord_channel_id": discord_channel_id,
            "member_id": member_id,
        },
    )

    # Empty list means the insert was skipped: already claimed.
    return rows[0][0] if rows else None


async def member_ids_by_discord_id(discord_user_ids: list[int]) -> dict[int, int]:
    """Map Discord user ids to our members.id, for the people we know about.

    Anyone holding the role who is not in `members` is simply absent from the
    result -- the caller skips them rather than inventing a row for them.
    """
    if not discord_user_ids:
        return {}

    #
    # Hint on passing a list to SQL: psycopg turns a Python list into a
    # PostgreSQL array, and the operator that tests membership in an array is
    #     some_column = ANY(%(ids)s)
    # Do NOT try to build an IN (...) clause by string-formatting the ids in.
    rows = await fetch(
        """
        SELECT discord_user_id, id
        FROM members
        WHERE is_active = TRUE
        AND discord_user_id = ANY(%(ids)s)
        """,
        {"ids": discord_user_ids},
    )

    return {discord_user_id: member_id for discord_user_id, member_id in rows}


async def mark_sent(notification_id: int, discord_message_id: int) -> None:
    """Record that the message actually went out."""
    await execute(
        """
        UPDATE notifications
        SET status = 'sent',
            sent_at = now(),
            discord_message_id = %(discord_message_id)s
        WHERE id = %(notification_id)s
        """,
        {
            "notification_id": notification_id,
            "discord_message_id": discord_message_id,
        },
    )


async def mark_failed(notification_id: int, error_detail: str) -> None:
    """Record that the send failed, and why."""
    await execute(
        """
        UPDATE notifications
        SET status = 'failed',
            error_detail = %(error_detail)s
        WHERE id = %(notification_id)s
        """,
        {
            "notification_id": notification_id,
            "error_detail": error_detail,
        },
    )


# ---------------------------------------------------------------------------
# Birthday sync
# ---------------------------------------------------------------------------

async def member_ids_by_name(name: str) -> list[int]:
    """Active members whose display_name matches, case- and space-insensitively.

    Returns a list rather than one id on purpose: two officers named "Alex"
    is a real possibility, and the caller must be able to tell "no match" from
    "ambiguous match" instead of silently picking one.
    """
    rows = await fetch(
        """
        SELECT id
        FROM members
        WHERE is_active
          AND lower(btrim(display_name)) = lower(btrim(%(name)s))
        """,
        {"name": name},
    )
    return [row[0] for row in rows]


async def set_birthday(member_id: int, birth_month: int, birth_day: int) -> None:
    """Store month and day. No year is ever written -- the column does not exist."""
    await execute(
        """
        UPDATE members
        SET birth_month = %(birth_month)s,
            birth_day   = %(birth_day)s
        WHERE id = %(member_id)s
        """,
        {"member_id": member_id, "birth_month": birth_month, "birth_day": birth_day},
    )


async def start_sync_run(source: str) -> int:
    """Open a sync_runs row and return its id."""
    rows = await fetch(
        "INSERT INTO sync_runs (source, status) VALUES (%(source)s, 'running') RETURNING id",
        {"source": source},
    )
    return rows[0][0]


async def finish_sync_run(
    run_id: int,
    status: str,
    rows_read: int,
    rows_upserted: int,
    rows_rejected: int,
    error_detail: str | None = None,
) -> None:
    """Close a sync_runs row with its outcome and counts."""
    await execute(
        """
        UPDATE sync_runs
        SET status        = %(status)s,
            finished_at   = now(),
            rows_read     = %(rows_read)s,
            rows_upserted = %(rows_upserted)s,
            rows_rejected = %(rows_rejected)s,
            error_detail  = %(error_detail)s
        WHERE id = %(run_id)s
        """,
        {
            "run_id": run_id,
            "status": status,
            "rows_read": rows_read,
            "rows_upserted": rows_upserted,
            "rows_rejected": rows_rejected,
            "error_detail": error_detail,
        },
    )


async def record_reject(
    run_id: int, row_number: int, raw_row: dict, reason: str
) -> None:
    """Quarantine one bad row, keeping it verbatim so it can be diagnosed.

    Jsonb() is required: psycopg will not guess that a dict means jsonb.
    """
    await execute(
        """
        INSERT INTO sync_rejects (sync_run_id, row_number, raw_row, reason)
        VALUES (%(run_id)s, %(row_number)s, %(raw_row)s, %(reason)s)
        """,
        {
            "run_id": run_id,
            "row_number": row_number,
            "raw_row": Jsonb(raw_row),
            "reason": reason,
        },
    )


# ---------------------------------------------------------------------------
# Birthdays
# ---------------------------------------------------------------------------

async def todays_birthdays() -> list[dict]:
    """Active members whose birthday is today in the club's timezone.

    The query already excludes anyone wished this calendar year, and already
    handles Feb 29 falling back to Feb 28 in non-leap years.
    """
    return await fetch_dicts(
        read_sql_file("todays_birthdays.sql"), {"club_tz": CLUB_TIMEZONE}
    )


async def claim_birthday(
    member_id: int, birthday_year: int, discord_channel_id: int
) -> int | None:
    """Reserve the right to wish one person once in one calendar year.

    Same claim-then-send shape as reminders. The index behind it is
    notifications_birthday_once, keyed on (member_id, birthday_year, delivery,
    discord_channel_id) -- so a restart on someone's birthday cannot double-wish.
    """
    rows = await fetch(
        """
        INSERT INTO notifications
            (kind, delivery, member_id, birthday_year, discord_channel_id, status)
        VALUES
            ('birthday', 'channel', %(member_id)s, %(birthday_year)s,
             %(discord_channel_id)s, 'pending')
        ON CONFLICT DO NOTHING
        RETURNING id
        """,
        {
            "member_id": member_id,
            "birthday_year": birthday_year,
            "discord_channel_id": discord_channel_id,
        },
    )
    return rows[0][0] if rows else None


async def sync_rejects_for_run(run_id: int, limit: int = 15) -> list[tuple]:
    """The rejected rows from one sync run, for the report DM."""
    return await fetch(
        """
        SELECT row_number, reason
        FROM sync_rejects
        WHERE sync_run_id = %(run_id)s
        ORDER BY row_number
        LIMIT %(limit)s
        """,
        {"run_id": run_id, "limit": limit},
    )


# ---------------------------------------------------------------------------
# Roster snapshots
# ---------------------------------------------------------------------------
#
# member_teams holds current state and nothing else -- migration 003 removed
# join/leave dates because backfilling them would have meant inventing data.
# These tables are where team history lives instead: what was *observed* to be
# true on a given day, appended once and never edited. Two snapshots compared
# is a real answer to "who joined this quarter"; a hand-typed date is not.

async def teams_with_roles() -> list[dict]:
    """Active teams that map to a Discord role, so a snapshot can be taken."""
    return await fetch_dicts(
        """
        SELECT id, slug, name, discord_role_id
        FROM teams
        WHERE is_active
          AND discord_role_id IS NOT NULL
        ORDER BY id
        """
    )


async def active_members() -> list[dict]:
    """Everyone the bot knows about, keyed later by their Discord id."""
    return await fetch_dicts(
        "SELECT id, discord_user_id, display_name, is_officer FROM members WHERE is_active"
    )


async def roster_snapshot_taken_today(club_tz: str) -> bool:
    """Has a snapshot already been recorded today, in club-local time?

    Guards against the startup catch-up writing a second snapshot for a day
    that already has one. Duplicates would not corrupt anything, but one row
    per team per day keeps later queries from needing to de-duplicate.
    """
    rows = await fetch(
        """
        SELECT 1
        FROM roster_snapshots
        WHERE (taken_at AT TIME ZONE %(club_tz)s)::date
            = (now()    AT TIME ZONE %(club_tz)s)::date
        LIMIT 1
        """,
        {"club_tz": club_tz},
    )
    return bool(rows)


async def write_roster_snapshot(entries: list[dict], source: str = "discord") -> tuple[int, int]:
    """Record one snapshot and its rows. Returns (snapshot_id, rows_written).

    Header and rows go in ONE transaction: a snapshot row with no member rows
    would read, months later, as the day the whole club quit.
    """
    if not entries:
        raise ValueError("refusing to write an empty roster snapshot")

    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "INSERT INTO roster_snapshots (source) VALUES (%(source)s) RETURNING id",
            {"source": source},
        )
        row = await cur.fetchone()
        assert row is not None
        snapshot_id = row[0]

        await cur.executemany(
            """
            INSERT INTO roster_snapshot_members
                (snapshot_id, member_id, team_id, is_officer)
            VALUES
                (%(snapshot_id)s, %(member_id)s, %(team_id)s, %(is_officer)s)
            ON CONFLICT DO NOTHING
            """,
            [dict(entry, snapshot_id=snapshot_id) for entry in entries],
        )

    return snapshot_id, len(entries)


# ---------------------------------------------------------------------------
# Attendance
# ---------------------------------------------------------------------------

async def member_for_discord_user(discord_user_id: int) -> dict | None:
    """The members row for a Discord user, or None if they are not registered."""
    rows = await fetch_dicts(
        """
        SELECT id, display_name, is_officer
        FROM members
        WHERE is_active AND discord_user_id = %(discord_user_id)s
        """,
        {"discord_user_id": discord_user_id},
    )
    return rows[0] if rows else None


async def meetings_for_rollcall(club_tz: str) -> list[dict]:
    """Meetings worth taking attendance for: recently past, and soon upcoming.

    Capped at 25 because that is the hard limit on options in a Discord select.
    """
    return await fetch_dicts(
        """
        SELECT
            o.id,
            o.title,
            t.slug AS team_slug,
            to_char(o.starts_at AT TIME ZONE %(club_tz)s, 'Dy DD Mon HH24:MI') AS when_local,
            (SELECT count(*) FROM attendance a WHERE a.occurrence_id = o.id) AS logged
        FROM meeting_occurrences o
        JOIN teams t ON t.id = o.team_id
        WHERE o.status = 'scheduled'
          AND o.starts_at BETWEEN now() - interval '30 days'
                              AND now() + interval '14 days'
        ORDER BY o.starts_at DESC
        LIMIT 25
        """,
        {"club_tz": club_tz},
    )


async def team_members_for_occurrence(occurrence_id: int) -> list[dict]:
    """Everyone eligible to attend one meeting: the active members of its team."""
    return await fetch_dicts(
        """
        SELECT m.id, m.display_name
        FROM meeting_occurrences mo
        JOIN member_teams mt 
        ON mt.team_id = mo.team_id
        JOIN members m 
        ON m.id = mt.member_id
        WHERE mo.id = %(occurrence_id)s
        AND m.is_active
        ORDER BY m.display_name
        """,
        {"occurrence_id": occurrence_id},
    )


async def present_member_ids(occurrence_id: int) -> set[int]:
    """Who is already marked present for this meeting.

    Drives the pre-checked boxes when the form is reopened, which is what makes
    editing an earlier roll call possible rather than starting from scratch.
    """
    rows = await fetch(
        """
        SELECT member_id
        FROM attendance
        WHERE occurrence_id = %(occurrence_id)s
        AND status = 'present'
        """,
        {"occurrence_id": occurrence_id},
    )
    return {row[0] for row in rows}


async def record_attendance(
    occurrence_id: int,
    present_ids: set[int],
    candidate_ids: list[int],
    recorded_by: int | None,
    source: str = "manual",
) -> tuple[int, int]:
    """Write the full attendance state for one meeting. Returns (present, absent).

    Deliberately writes a row for EVERY candidate, not just the ones present.
    "We know Ben was absent" and "nobody took attendance" are different facts,
    and only an explicit row can tell them apart -- without it, an attendance
    rate has no denominator.

    Re-running overwrites, so submitting the form twice is safe and the second
    submission wins. That is what makes the form editable.
    """
    if not candidate_ids:
        return (0, 0)

    params = [
        {
            "occurrence_id": occurrence_id,
            "member_id": member_id,
            "status": "present" if member_id in present_ids else "absent",
            "source": source,
            "recorded_by": recorded_by,
        }
        for member_id in candidate_ids
    ]

    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.executemany(
            """
            INSERT INTO attendance
                (occurrence_id, member_id, status, source, recorded_by)
            VALUES
                (%(occurrence_id)s, %(member_id)s, %(status)s, %(source)s, %(recorded_by)s)
            ON CONFLICT (occurrence_id, member_id) DO UPDATE
            SET status = EXCLUDED.status,
                source = EXCLUDED.source,
                recorded_by = EXCLUDED.recorded_by,
                recorded_at = now()
            """,
            params,
        )

    present = len([m for m in candidate_ids if m in present_ids])
    return (present, len(candidate_ids) - present)
