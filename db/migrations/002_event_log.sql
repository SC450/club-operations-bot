-- Applied by db/migrate.py, which wraps this file in a single transaction.
-- If you run it by hand, use:  psql -1 -f <this file>   (-1 = one transaction).
--
-- 002_event_log.sql
-- The "events" half of the database. Every table here only ever grows, one row
-- per thing that actually happened. This is the half that turns a bot into a
-- data project: after a quarter of meetings it is a real time-series dataset
-- about a real organization.
--
-- Rule of thumb: config tables answer "how is it set up?", event tables answer
-- "what happened, to whom, and when?". Only the second kind supports trend,
-- retention, and cohort questions.

-- ---------------------------------------------------------------------------
-- notifications
-- ---------------------------------------------------------------------------
-- Every message the bot sends, reminder or birthday, channel post or DM.
-- It is simultaneously the analytics fact table AND the idempotency ledger:
-- the bot writes the row *first*, and only sends if the write succeeded.
CREATE TABLE notifications (
    id                 integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind               text NOT NULL CHECK (kind IN ('meeting_reminder','birthday')),
    delivery           text NOT NULL CHECK (delivery IN ('channel','dm')),

    occurrence_id      integer REFERENCES meeting_occurrences(id) ON DELETE CASCADE,
    -- NULL member_id on a channel post: the audience is the whole channel.
    member_id          integer REFERENCES members(id) ON DELETE CASCADE,
    team_id            integer REFERENCES teams(id)   ON DELETE SET NULL,

    -- How far ahead of the meeting this went out. The independent variable in
    -- "which lead time correlates with turnout?".
    lead_time_minutes  integer,
    -- Calendar year of the birthday being wished; the dedupe key for birthdays.
    birthday_year      smallint,

    discord_channel_id bigint,
    discord_message_id bigint,
    status             text NOT NULL DEFAULT 'sent'
                            CHECK (status IN ('pending','sent','failed','skipped')),
    error_detail       text,
    created_at         timestamptz NOT NULL DEFAULT now(),
    sent_at            timestamptz,

    -- Shape constraints: one table holding two kinds of event needs to police
    -- which columns each kind is allowed to leave empty.
    CONSTRAINT notifications_reminder_shape CHECK (
        kind <> 'meeting_reminder'
        OR (occurrence_id IS NOT NULL AND lead_time_minutes IS NOT NULL)
    ),
    CONSTRAINT notifications_birthday_shape CHECK (
        kind <> 'birthday'
        OR (member_id IS NOT NULL AND birthday_year IS NOT NULL)
    )
);

-- THE most important two lines in this schema. They make double-sending
-- physically impossible, not merely unlikely -- if the bot crashes and
-- restarts mid-run, the retry hits a unique violation and is absorbed.
--
-- NULLS NOT DISTINCT (PostgreSQL 15+) makes two rows with the same NULL
-- member_id collide. Without it, every channel post would look unique and the
-- guarantee would silently do nothing.
CREATE UNIQUE INDEX notifications_reminder_once
    ON notifications (occurrence_id, lead_time_minutes, delivery, member_id)
    NULLS NOT DISTINCT
    WHERE kind = 'meeting_reminder';

CREATE UNIQUE INDEX notifications_birthday_once
    ON notifications (member_id, birthday_year, delivery, discord_channel_id)
    NULLS NOT DISTINCT
    WHERE kind = 'birthday';

CREATE INDEX notifications_created_at_idx ON notifications (created_at);

-- ---------------------------------------------------------------------------
-- attendance
-- ---------------------------------------------------------------------------
-- Who actually showed up. `source` records how we know, because a self-report
-- reaction and an officer's roll call are not equally trustworthy and you will
-- want to filter on that later.
CREATE TABLE attendance (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurrence_id integer NOT NULL REFERENCES meeting_occurrences(id) ON DELETE CASCADE,
    member_id     integer NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    status        text NOT NULL CHECK (status IN ('present','late','excused','absent')),
    source        text NOT NULL CHECK (source IN ('manual','voice','reaction')),
    recorded_at   timestamptz NOT NULL DEFAULT now(),
    recorded_by   integer REFERENCES members(id) ON DELETE SET NULL,

    UNIQUE (occurrence_id, member_id)
);

CREATE INDEX attendance_member_idx ON attendance (member_id);

-- ---------------------------------------------------------------------------
-- notification_reactions
-- ---------------------------------------------------------------------------
-- Engagement signal: did anyone react to the reminder? Cheap to collect via
-- an on_raw_reaction_add listener, and it is the join that lets you ask
-- whether reacting to a reminder predicts showing up.
CREATE TABLE notification_reactions (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    notification_id integer NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    member_id       integer REFERENCES members(id) ON DELETE SET NULL,
    emoji           text NOT NULL,
    reacted_at      timestamptz NOT NULL DEFAULT now(),

    UNIQUE (notification_id, member_id, emoji)
);

-- ---------------------------------------------------------------------------
-- roster snapshots
-- ---------------------------------------------------------------------------
-- A periodic photograph of who is on which team. member_teams tracks changes
-- the bot is told about; snapshots catch the ones it is not, and give you a
-- clean weekly grain for headcount and churn charts.
CREATE TABLE roster_snapshots (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    taken_at timestamptz NOT NULL DEFAULT now(),
    source   text NOT NULL DEFAULT 'discord'
);

CREATE TABLE roster_snapshot_members (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    snapshot_id integer NOT NULL REFERENCES roster_snapshots(id) ON DELETE CASCADE,
    member_id   integer NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    -- NULL = in the server but on no team.
    team_id     integer REFERENCES teams(id) ON DELETE CASCADE,
    is_officer  boolean NOT NULL DEFAULT false
);

CREATE UNIQUE INDEX roster_snapshot_members_unique
    ON roster_snapshot_members (snapshot_id, member_id, team_id)
    NULLS NOT DISTINCT;

-- ---------------------------------------------------------------------------
-- ETL observability
-- ---------------------------------------------------------------------------
-- One row per Google Sheets sync. Being able to say "the pipeline logs every
-- run, validates rows, and quarantines bad ones instead of crashing" is worth
-- more in an interview than the sync itself.
CREATE TABLE sync_runs (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source        text NOT NULL,                    -- 'google_sheets:birthdays'
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    status        text NOT NULL DEFAULT 'running'
                       CHECK (status IN ('running','success','failed')),
    rows_read     integer NOT NULL DEFAULT 0,
    rows_upserted integer NOT NULL DEFAULT 0,
    rows_rejected integer NOT NULL DEFAULT 0,
    error_detail  text
);

-- Rows that failed validation, kept verbatim as jsonb so you can see exactly
-- what the spreadsheet contained. A pipeline that silently drops bad rows is
-- a pipeline nobody can debug.
CREATE TABLE sync_rejects (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sync_run_id integer NOT NULL REFERENCES sync_runs(id) ON DELETE CASCADE,
    row_number  integer,
    raw_row     jsonb NOT NULL,
    reason      text  NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

