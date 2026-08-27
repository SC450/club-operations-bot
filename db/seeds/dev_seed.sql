-- Minimal local development data: five members, enough to exercise the
-- birthday job and one reminder series. All invented.
--
-- Re-runnable: it clears the tables it populates first.
--
--   psql "$DATABASE_URL" -f db/seeds/dev_seed.sql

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

-- Placeholder role/channel IDs -- swap in your own from Discord.
INSERT INTO teams (slug, name, discord_role_id, discord_channel_id) VALUES
    ('dev', 'Dev Team', 100000000000000001, 100000000000000002),
    ('events', 'Events Team', 100000000000000003, 100000000000000004),
    ('marketing', 'Marketing Team', 100000000000000005, 100000000000000006),
    ('finance', 'Finance Team', 100000000000000007, 100000000000000008),
    ('summer_project', 'Summer Project', 100000000000000009, 100000000000000010);


INSERT INTO members (discord_user_id, display_name, is_officer, birth_month, birth_day, joined_org_on) VALUES
    (300000000000000001, 'Ava',   true,   3, 14, DATE '2025-09-25'),
    (300000000000000002, 'Ben',   true,   8, 22, DATE '2025-09-25'),
    (300000000000000003, 'Chloe', true,   2, 29, DATE '2025-10-02'),  -- leap-day case
    (300000000000000004, 'Dev',   false, 11,  5, DATE '2026-01-12'),
    (300000000000000005, 'Elena', false, NULL, NULL, DATE '2026-01-12');  -- declined to share


INSERT INTO member_teams (member_id, team_id, role_title) VALUES
    (1, 1, 'Events Lead'),
    (2, 2, 'Marketing Lead'),
    (3, 3, 'Dev Lead'),
    (4, 1, NULL),
    (5, 2, NULL);


INSERT INTO meeting_series
    (team_id, title, day_of_week, start_time_local, duration_minutes, location, effective_from, effective_to) VALUES
    (5, 'Summer Project Meeting', 6, TIME '17:00', 60, 'Dev VC', CURRENT_DATE - 60, CURRENT_DATE + 90);
    -- (1, 'Events Weekly Sync',  2, TIME '18:00', 60, 'Meeting Room A', CURRENT_DATE - 30, CURRENT_DATE + 90),
    -- (2, 'Marketing Standup',   4, TIME '17:00', 45, 'Discord VC',     CURRENT_DATE - 30, CURRENT_DATE + 90),
    -- (3, 'Dev Work Session',    6, TIME '13:00', 120,'Lab B240',       CURRENT_DATE - 30, CURRENT_DATE + 90);


-- Two rules per series: a morning-of channel post and an hour-ahead DM.
INSERT INTO reminder_rules (series_id, lead_time_minutes, post_to_channel, send_dm) VALUES
    (1, 540, true, false),  -- 9 hours ahead, for the morning of the meeting
    (1, 60, false, true);   -- 1 hour ahead, for a DM
    -- (1, 1440, true,  false),
    -- (1,   60, false, true),
    -- (2, 1440, true,  false),
    -- (3, 1440, true,  false),
    -- (3,   60, false, true);

COMMIT;
