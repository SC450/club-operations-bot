-- Smoke-test data: one team, one member, one meeting a few minutes out.
-- Use this to watch a reminder actually fire end to end. All invented.
--
-- Re-runnable: it clears the tables it populates first.
--
--   psql "$DATABASE_URL" -f db/seeds/test_seed.sql

BEGIN;

-- Safety guard: refuse to run against a remote server.
-- This file TRUNCATEs. DATABASE_URL may well be pointed at production right
-- now, and a managed Postgres host has no second copy of your data.
DO $guard$
BEGIN
    IF inet_server_addr() IS NOT NULL
       AND host(inet_server_addr()) NOT IN ('127.0.0.1', '::1') THEN
        RAISE EXCEPTION
            'Refusing to seed remote database at % -- seeds are local-only',
            host(inet_server_addr());
    END IF;
END
$guard$;

TRUNCATE notification_reactions, notifications, attendance,
         roster_snapshot_members, roster_snapshots,
         sync_rejects, sync_runs,
         meeting_occurrences, reminder_rules, meeting_series,
         member_teams, members, teams
    RESTART IDENTITY CASCADE;

-- Point these at a private test server you control, not a live one.
INSERT INTO teams (slug, name, discord_role_id, discord_channel_id) VALUES
    ('dev', 'Dev Team', 100000000000000001, 100000000000000002);


INSERT INTO members (discord_user_id, display_name, is_officer, birth_month, birth_day, joined_org_on) VALUES
    (400000000000000001, 'Ava', true, 3, 14, DATE '2025-09-25');


INSERT INTO member_teams (member_id, team_id, role_title) VALUES
    (1, 1, 'Game Designer');


INSERT INTO meeting_series
    (team_id, title, day_of_week, start_time_local, duration_minutes, location, effective_from, effective_to) VALUES
    (1, 'Test Meeting', 0, TIME '03:00', 60, 'Discord VC', CURRENT_DATE - 60, CURRENT_DATE + 90);


-- Two rules per series: a morning-of channel post and an hour-ahead DM.
INSERT INTO reminder_rules (series_id, lead_time_minutes, post_to_channel, send_dm) VALUES
    (1, 540, true, false),  -- 9 hours ahead, for the morning of the meeting
    (1, 30, false, true);   -- 30 minutes ahead, for a DM

COMMIT;
