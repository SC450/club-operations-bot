# club_operations_bot

A Discord bot that automates the recurring admin work of running a student
organization. It posts meeting reminders to each team's channel (and DMs the
team role), wishes members happy birthday, syncs the roster from a Google
Sheet, and logs every send to Postgres so engagement can be analyzed later.

Built for a real university club; this is a generalized, public copy with all
member data replaced by fictional placeholders.

## What it does

- **Meeting reminders.** Recurring series expand into dated occurrences. Each
  series can carry several reminder rules -- e.g. a channel post the morning of
  and a DM 30 minutes ahead.
- **Birthdays.** Wishes each member once a year, month + day only. Members who
  declined to share are stored as `NULL` and skipped.
- **Roster sync.** Pulls names and birthdays from a Google Sheet, cleans the
  free-text a human typed, and reports anything that failed to parse instead of
  guessing.
- **`/rollcall`.** Slash command reporting current roster and team membership.
- **Exactly-once sending.** `notifications` is both the analytics fact table and
  the idempotency ledger: the bot inserts the row *before* sending, and a unique
  index makes a repeat send impossible across restarts and redeploys.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cp .env.example .env          # then fill in DISCORD_TOKEN and the channel IDs

createdb club_operations_bot
.venv/bin/python -m db.migrate                  # apply schema
psql "$DATABASE_URL" -f db/seeds/dev_seed.sql   # local dev data only
```

`python -m db.migrate --status` shows what is applied and what is pending.
`python -m bot.check_db` verifies whatever `DATABASE_URL` currently points at.

Run the bot with `.venv/bin/python -m bot.main`.

## Layout

```
db/migrations/   numbered .sql files, applied once each, in order
db/queries/      reference queries the bot runs (and you can paste into psql)
db/seeds/        local development data -- never run against production
db/migrate.py    forward-only migration runner
bot/             the Discord client
```

### Seeds

All three are fictional and safe to run locally. Each refuses to execute
against a non-loopback host, because they begin with `TRUNCATE`.

| File | Purpose |
| --- | --- |
| `club_seed.sql` | A full 20-member, 5-team example org -- the shape the schema is designed around |
| `dev_seed.sql`  | Five members, enough to exercise the birthday and reminder jobs |
| `test_seed.sql` | One team, one member, one meeting -- to watch a reminder fire end to end |

Replace them with your own roster before deploying. Keep real member data out
of version control.

## Database notes

- All instants are `timestamptz`. Recurring wall-clock times are stored as a
  bare `time` plus a named timezone and converted with `AT TIME ZONE`, so a
  17:00 meeting stays at 17:00 across a DST boundary.
- Birthdays are month + day only. No years are stored.
- Migration files must not contain `BEGIN`/`COMMIT` -- the runner owns the
  transaction. To apply one by hand, use `psql -1 -f`.

## Stack

Python 3.12, discord.py, psycopg 3, PostgreSQL, Google Sheets API. Deploys as a
container; see the `Dockerfile` and `Procfile`.
