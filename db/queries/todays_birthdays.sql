-- Members whose birthday is today in the club's timezone, excluding anyone
-- already wished this calendar year.
--
-- Parameter: %(club_tz)s  (e.g. 'America/Los_Angeles')
--
-- Note the timezone conversion on now(): the server may be in UTC, where it
-- is already tomorrow. Comparing against UTC's date would fire birthday
-- messages up to 8 hours early -- at 4pm the day before, in Pacific.

WITH today AS (
    SELECT (now() AT TIME ZONE %(club_tz)s)::date AS d
)
SELECT
    m.id            AS member_id,
    m.discord_user_id,
    m.display_name,
    EXTRACT(YEAR FROM today.d)::smallint AS birthday_year
FROM members m
CROSS JOIN today
WHERE m.is_active
  AND m.birth_month IS NOT NULL
  AND m.birth_month = EXTRACT(MONTH FROM today.d)
  AND (
        m.birth_day = EXTRACT(DAY FROM today.d)
        -- Feb 29 birthdays: in a non-leap year, wish them on Feb 28. Without
        -- this branch those members get skipped three years out of four.
        OR (m.birth_month = 2 AND m.birth_day = 29
            AND EXTRACT(MONTH FROM today.d) = 2
            AND EXTRACT(DAY   FROM today.d) = 28
            AND NOT (
                -- true when this year IS a leap year
                (mod(EXTRACT(YEAR FROM today.d)::int, 4) = 0
                 AND mod(EXTRACT(YEAR FROM today.d)::int, 100) <> 0)
                OR mod(EXTRACT(YEAR FROM today.d)::int, 400) = 0
            ))
  )
  AND NOT EXISTS (
        SELECT 1
        FROM notifications n
        WHERE n.kind          = 'birthday'
          AND n.member_id     = m.id
          AND n.birthday_year = EXTRACT(YEAR FROM today.d)
  );
