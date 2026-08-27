-- Applied by db/migrate.py, which wraps this file in a single transaction.
-- If you run it by hand, use:  psql -1 -f <this file>   (-1 = one transaction).
--
-- 001_core_schema.sql
-- The "configuration" half of the database: who is in the club, what teams
-- exist, and when meetings happen. These tables change slowly and are mostly
-- maintained by officers.
--
-- Conventions used throughout:
--   * Every table gets a surrogate integer primary key (`id`). Discord's own
--     IDs are stored alongside, but we never use them as primary keys -- if a
--     server is rebuilt or a member re-joins, our history survives.
--   * All instants are `timestamptz` (stored UTC, rendered in the client's
--     timezone). Wall-clock times that recur -- "6pm every Tuesday" -- are
--     stored as a bare `time` plus a named timezone, because 6pm Pacific is a
--     different UTC instant before and after daylight saving.
--   * Constraints live in the database, not only in Python. A bug in the bot
--     should not be able to write a nonsense row.

-- ---------------------------------------------------------------------------
-- teams
-- ---------------------------------------------------------------------------
-- One row per club team (events, marketing, dev, ...). Each maps to a Discord
-- role (for DM targeting) and a channel (for the reminder post).
CREATE TABLE teams (
    id                  integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slug                text    NOT NULL UNIQUE,   -- 'events', 'marketing'
    name                text    NOT NULL,          -- 'Events Team'
    -- Discord snowflakes are 64-bit unsigned. bigint (signed 64-bit) holds
    -- them comfortably for the next ~60 years. Never store them as int.
    discord_role_id     bigint  UNIQUE,
    discord_channel_id  bigint,
    is_active           boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- members
-- ---------------------------------------------------------------------------
-- One row per person. Birthdays are month + day only -- deliberately no year.
-- It is other people's personal data and the year buys us nothing.
CREATE TABLE members (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    discord_user_id bigint  NOT NULL UNIQUE,
    display_name    text    NOT NULL,
    is_officer      boolean NOT NULL DEFAULT false,
    birth_month     smallint CHECK (birth_month BETWEEN 1 AND 12),
    birth_day       smallint CHECK (birth_day   BETWEEN 1 AND 31),
    joined_org_on   date,
    is_active       boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),

    -- Either we know the whole birthday or none of it. This is the idiom for
    -- "these columns travel together".
    CONSTRAINT members_birthday_complete
        CHECK ((birth_month IS NULL) = (birth_day IS NULL))
);

-- Partial index: we only ever scan this for people who actually gave us a
-- birthday, so the index only covers those rows and stays tiny.
CREATE INDEX members_birthday_idx
    ON members (birth_month, birth_day)
    WHERE birth_month IS NOT NULL;

-- ---------------------------------------------------------------------------
-- member_teams
-- ---------------------------------------------------------------------------
-- Many-to-many, and *historical*: when someone leaves a team we set `left_on`
-- rather than deleting the row. That is what makes retention analysis possible
-- later -- a deleted row is a question you can never answer again.
CREATE TABLE member_teams (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    member_id  integer NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    team_id    integer NOT NULL REFERENCES teams(id)   ON DELETE CASCADE,
    role_title text,                                   -- 'Events Lead', etc.
    joined_on  date NOT NULL DEFAULT CURRENT_DATE,
    left_on    date,

    CONSTRAINT member_teams_left_after_joined
        CHECK (left_on IS NULL OR left_on >= joined_on)
);

-- A person can be on a team once *at a time*, but may re-join later. A partial
-- unique index expresses exactly that; a plain UNIQUE could not.
CREATE UNIQUE INDEX member_teams_one_active_membership
    ON member_teams (member_id, team_id)
    WHERE left_on IS NULL;

-- ---------------------------------------------------------------------------
-- meeting_series
-- ---------------------------------------------------------------------------
-- The *rule*, not the meetings: "Events team meets Tuesdays at 18:00 Pacific
-- from Sep 22 until finals week." One row here generates dozens of
-- occurrences, so nobody has to hand-enter a weekly meeting forever.
CREATE TABLE meeting_series (
    id               integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- NULL team_id means an all-club meeting.
    team_id          integer REFERENCES teams(id) ON DELETE CASCADE,
    title            text    NOT NULL,
    -- 0 = Sunday .. 6 = Saturday, matching EXTRACT(DOW FROM date).
    day_of_week      smallint NOT NULL CHECK (day_of_week BETWEEN 0 AND 6),
    start_time_local time     NOT NULL,
    duration_minutes integer  NOT NULL DEFAULT 60 CHECK (duration_minutes > 0),
    timezone         text     NOT NULL DEFAULT 'America/Los_Angeles',
    location         text,
    effective_from   date     NOT NULL,
    effective_to     date,
    is_active        boolean  NOT NULL DEFAULT true,
    created_at       timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT meeting_series_valid_window
        CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

-- ---------------------------------------------------------------------------
-- meeting_occurrences
-- ---------------------------------------------------------------------------
-- A single concrete meeting at a single instant. Generated from a series by a
-- scheduled job, or inserted by hand with series_id = NULL for a one-off.
-- Everything downstream (reminders, attendance) hangs off this table.
CREATE TABLE meeting_occurrences (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    series_id     integer REFERENCES meeting_series(id) ON DELETE SET NULL,
    team_id       integer REFERENCES teams(id) ON DELETE CASCADE,
    title         text NOT NULL,
    starts_at     timestamptz NOT NULL,
    ends_at       timestamptz NOT NULL,
    location      text,
    status        text NOT NULL DEFAULT 'scheduled'
                       CHECK (status IN ('scheduled','canceled','completed')),
    cancel_reason text,
    created_at    timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT meeting_occurrences_ends_after_starts CHECK (ends_at > starts_at)
);

-- This index is the whole idempotency story for occurrence generation: re-run
-- the generator as often as you like and ON CONFLICT DO NOTHING absorbs the
-- duplicates. Partial, because one-off meetings have a NULL series_id.
CREATE UNIQUE INDEX meeting_occurrences_series_start
    ON meeting_occurrences (series_id, starts_at)
    WHERE series_id IS NOT NULL;

CREATE INDEX meeting_occurrences_starts_at_idx
    ON meeting_occurrences (starts_at)
    WHERE status = 'scheduled';

-- ---------------------------------------------------------------------------
-- reminder_rules
-- ---------------------------------------------------------------------------
-- "Remind 24 hours ahead in the channel, and 60 minutes ahead by DM."
-- Storing lead time as data rather than hardcoding it in Python is what lets
-- you later ask: does a 24h reminder or a 1h reminder produce better turnout?
CREATE TABLE reminder_rules (
    id                integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    series_id         integer REFERENCES meeting_series(id) ON DELETE CASCADE,
    team_id           integer REFERENCES teams(id) ON DELETE CASCADE,
    lead_time_minutes integer NOT NULL CHECK (lead_time_minutes > 0),
    post_to_channel   boolean NOT NULL DEFAULT true,
    send_dm           boolean NOT NULL DEFAULT false,
    is_active         boolean NOT NULL DEFAULT true,
    created_at        timestamptz NOT NULL DEFAULT now(),

    -- A rule attaches to exactly one of a series or a team, never both,
    -- never neither. num_nonnulls() is the clean way to say that.
    CONSTRAINT reminder_rules_scope_exactly_one
        CHECK (num_nonnulls(series_id, team_id) = 1)
);

-- ---------------------------------------------------------------------------
-- updated_at maintenance
-- ---------------------------------------------------------------------------
-- A trigger beats remembering to set updated_at in every UPDATE you write.
CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE TRIGGER members_set_updated_at
    BEFORE UPDATE ON members
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

