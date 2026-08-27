-- Who joined or left each team between two roster snapshots.
--
-- This is what replaced member_teams.joined_on. Rather than trusting a date
-- somebody typed, it compares what was observed to be true on two days and
-- reports the difference. Accurate from the first snapshot forward, and it
-- catches role changes nobody bothered to announce.
--
-- Parameters: %(from_snapshot)s, %(to_snapshot)s

WITH before AS (
    SELECT member_id, team_id
    FROM roster_snapshot_members
    WHERE snapshot_id = %(from_snapshot)s
      AND team_id IS NOT NULL
),
after AS (
    SELECT member_id, team_id
    FROM roster_snapshot_members
    WHERE snapshot_id = %(to_snapshot)s
      AND team_id IS NOT NULL
)
SELECT
    t.slug              AS team,
    m.display_name      AS member,
    'joined'            AS change
FROM after a
JOIN members m ON m.id = a.member_id
JOIN teams   t ON t.id = a.team_id
WHERE NOT EXISTS (
    SELECT 1 FROM before b
    WHERE b.member_id = a.member_id AND b.team_id = a.team_id
)

UNION ALL

SELECT
    t.slug,
    m.display_name,
    'left'
FROM before b
JOIN members m ON m.id = b.member_id
JOIN teams   t ON t.id = b.team_id
WHERE NOT EXISTS (
    SELECT 1 FROM after a
    WHERE a.member_id = b.member_id AND a.team_id = b.team_id
)

ORDER BY team, change, member;
