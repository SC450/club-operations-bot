-- Go-live readiness check. Run against whatever database the bot is using:
--
--     .venv/bin/python -m db.run_query db/queries/preflight.sql
--
-- Every row returned is something that will be silently missing in production.
-- No rows means nothing here needs attention.

-- A team with no channel can never receive a reminder post.
SELECT 'team has no channel id' AS issue, slug AS detail
FROM teams WHERE is_active AND discord_channel_id IS NULL

UNION ALL
-- A team with no role can never receive DM reminders, and is invisible to
-- roster snapshots.
SELECT 'team has no role id', slug
FROM teams WHERE is_active AND discord_role_id IS NULL

UNION ALL
-- A team with no meeting series will never generate an occurrence, so it will
-- never produce a reminder. Often intentional over the summer -- but it should
-- be a decision, not a surprise in week one.
SELECT 'team has no meeting series', t.slug
FROM teams t
WHERE t.is_active
  AND NOT EXISTS (SELECT 1 FROM meeting_series s WHERE s.team_id = t.id AND s.is_active)

UNION ALL
-- A series with no reminder rule generates meetings nobody is told about.
SELECT 'series has no reminder rule', s.title
FROM meeting_series s
WHERE s.is_active
  AND NOT EXISTS (
      SELECT 1 FROM reminder_rules r
      WHERE r.is_active AND (r.series_id = s.id OR r.team_id = s.team_id))

UNION ALL
-- An active series whose window has already closed stops producing meetings.
SELECT 'series window has expired', title || ' (ended ' || effective_to || ')'
FROM meeting_series
WHERE is_active AND effective_to IS NOT NULL AND effective_to < CURRENT_DATE

UNION ALL
-- No upcoming meetings at all means the generator has not been run recently.
SELECT 'no future meeting occurrences', 'run generate_occurrences.sql'
WHERE NOT EXISTS (SELECT 1 FROM meeting_occurrences
                  WHERE starts_at > now() AND status = 'scheduled')

UNION ALL
-- Members on no team get no DM reminders, however many birthdays they have.
SELECT 'member on no team', display_name
FROM members m
WHERE m.is_active
  AND NOT EXISTS (SELECT 1 FROM member_teams mt WHERE mt.member_id = m.id)

UNION ALL
-- Left-over test rows would suppress the real thing: a claimed reminder never
-- re-fires, and a claimed birthday_year blocks that person for the whole year.
SELECT 'leftover reminder claim on a future meeting', n.id::text
FROM notifications n
JOIN meeting_occurrences o ON o.id = n.occurrence_id
WHERE n.kind = 'meeting_reminder' AND o.starts_at > now()

UNION ALL
SELECT 'leftover birthday claim for this year',
       m.display_name || ' (' || n.birthday_year || ')'
FROM notifications n JOIN members m ON m.id = n.member_id
WHERE n.kind = 'birthday'
  AND n.birthday_year = EXTRACT(YEAR FROM CURRENT_DATE)

ORDER BY 1, 2;
