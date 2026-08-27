-- Example organization roster: a full multi-team org, the shape this bot is
-- built for. Every person, Discord ID, and birthday below is invented.
--
-- Discord snowflakes here use an obviously-fake 20000000000000000x range so
-- they can never collide with a real account. Replace the whole file with your
-- own roster before running it against anything you care about.
--
-- Re-runnable: it clears the tables it populates first.
--
--   psql "$DATABASE_URL" -f db/seeds/club_seed.sql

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

-- Role and channel IDs are placeholders. Copy the real ones out of Discord
-- with Developer Mode enabled (right-click -> Copy Role/Channel ID).
INSERT INTO teams (slug, name, discord_role_id, discord_channel_id) VALUES
    ('dev', 'Dev Team', 100000000000000001, 100000000000000002),
    ('events', 'Events Team', 100000000000000003, 100000000000000004),
    ('marketing', 'Marketing Team', 100000000000000005, 100000000000000006),
    ('finance', 'Finance Team', 100000000000000007, 100000000000000008),
    ('summer_project', 'Summer Project', 100000000000000009, 100000000000000010);


-- birth_month/birth_day are NULL for anyone who declined to share. The
-- birthday job skips them; it never guesses.
INSERT INTO members (discord_user_id, display_name, is_officer, birth_month, birth_day, joined_org_on) VALUES
    (200000000000000001, 'Ava',    true,     3, 14, DATE '2024-08-01'),
    (200000000000000002, 'Ben',    true,    11,  1, DATE '2024-10-29'),
    (200000000000000003, 'Chloe',  true,     2, 29, DATE '2025-07-14'),  -- leap-day case
    (200000000000000004, 'Dmitri', true,  NULL, NULL, DATE '2025-10-10'),
    (200000000000000005, 'Elena',  true,     6, 23, DATE '2025-10-10'),
    (200000000000000006, 'Felix',  true,  NULL, NULL, DATE '2025-10-28'),
    (200000000000000007, 'Greta',  true,     8,  4, DATE '2025-10-28'),
    (200000000000000008, 'Hana',   false,    7, 12, DATE '2025-10-28'),
    (200000000000000009, 'Ivan',   true,     1,  5, DATE '2025-10-28'),
    (200000000000000010, 'Jonas',  true,     5, 18, DATE '2025-10-28'),
    (200000000000000011, 'Kira',   true,    12, 30, DATE '2025-10-28'),
    (200000000000000012, 'Liam',   false, NULL, NULL, DATE '2025-10-28'),
    (200000000000000013, 'Mira',   false, NULL, NULL, DATE '2025-10-29'),
    (200000000000000014, 'Noor',   true,    10, 15, DATE '2025-10-30'),
    (200000000000000015, 'Omar',   false,    8, 18, DATE '2025-10-30'),
    (200000000000000016, 'Priya',  true,     1, 23, DATE '2025-11-04'),
    (200000000000000017, 'Quinn',  true,     4, 11, DATE '2026-01-15'),
    (200000000000000018, 'Rosa',   false,   11,  5, DATE '2026-01-15'),
    (200000000000000019, 'Theo',   true,  NULL, NULL, DATE '2026-01-15'),
    (200000000000000020, 'Uma',    true,     9,  7, DATE '2026-01-15');


-- A member can sit on several teams, with a different title on each.
INSERT INTO member_teams (member_id, team_id, role_title) VALUES
    -- Ava
    (1, 1, 'President'),
    (1, 5, 'Project Lead'),

    -- Ben
    (2, 1, 'VP Dev'),
    (2, 2, 'Events Staff'),
    (2, 5, 'Project Lead'),

    -- Chloe
    (3, 4, 'VP Finance'),
    (3, 5, 'Programmer'),

    -- Dmitri
    (4, 3, 'VP Marketing'),

    -- Elena
    (5, 3, 'Social Media'),

    -- Felix
    (6, 2, 'Events Staff'),
    (6, 3, 'Marketing Staff'),

    -- Greta
    (7, 4, 'Outreach & Collabs'),

    -- Ivan
    (9, 3, 'Social Media'),

    -- Jonas
    (10, 1, 'Workshop Lead'),
    (10, 2, 'VP Events'),
    (10, 5, 'Programmer'),

    -- Kira
    (11, 4, 'Finance Staff'),

    -- Noor
    (14, 2, 'VP Events'),
    (14, 5, 'Programmer'),

    -- Omar
    (15, 5, 'Modeler'),

    -- Priya
    (16, 1, 'Artist'),
    (16, 3, 'VP Art'),
    (16, 5, 'Artist'),

    -- Quinn
    (17, 2, 'Events Staff'),

    -- Theo
    (19, 1, 'UGC Lead'),
    (19, 3, 'Artist'),

    -- Uma
    (20, 1, 'Writer'),
    (20, 5, 'Writer');


INSERT INTO meeting_series
    (team_id, title, day_of_week, start_time_local, duration_minutes, location, effective_from, effective_to) VALUES
    (5, 'Summer Project Meeting', 6, TIME '17:00', 60, 'Dev VC', CURRENT_DATE - 60, CURRENT_DATE + 90);


-- Two rules per series: a morning-of channel post and an hour-ahead DM.
INSERT INTO reminder_rules (series_id, lead_time_minutes, post_to_channel, send_dm) VALUES
    (1, 540, true, false),  -- 9 hours ahead, for the morning of the meeting
    (1, 30, false, true);   -- 30 minutes ahead, for a DM

COMMIT;
