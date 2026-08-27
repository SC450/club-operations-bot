-- Get teams that meet on Saturdays
SELECT name
FROM teams
LEFT JOIN meeting_series
ON teams.id = meeting_series.team_id
WHERE meeting_series.day_of_week = 6;

-- Get members who are on the Dev Team
SELECT display_name
FROM members
LEFT JOIN member_teams
ON members.id = member_teams.member_id
LEFT JOIN teams
ON member_teams.team_id = teams.id
WHERE teams.slug = 'dev';

-- How many members has each team gained since January 1, 2026?
--
-- No longer answerable: migration 003 dropped member_teams.joined_on, because
-- backfilled join dates would all have been the day the data was typed in.
-- Once roster_snapshots is being written, this becomes a comparison between
-- two snapshots -- observed membership then vs now -- which is a real answer
-- rather than an invented one.

-- How many members does each team currently have?
SELECT t.name, COUNT(mt.member_id) AS team_members
FROM teams t
LEFT JOIN member_teams mt
ON t.id = mt.team_id
GROUP BY t.name;

-- Which teams in the next fortnight have no reminder rules set up?
SELECT t.name
FROM teams t
LEFT JOIN meeting_series ms
ON t.id = ms.team_id
LEFT JOIN reminder_rules rr
ON ms.id = rr.series_id
WHERE ms.effective_from <= CURRENT_DATE + 14
AND ms.effective_to >= CURRENT_DATE
AND rr.id IS NULL;
