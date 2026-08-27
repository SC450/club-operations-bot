-- Expand active meeting series into concrete occurrences for the next N days.
-- Safe to run every hour: the partial unique index on
-- (series_id, starts_at) absorbs everything already generated.
--
-- Parameter: %(horizon_days)s::int  (e.g. 60)

INSERT INTO meeting_occurrences (series_id, team_id, title, starts_at, ends_at, location)
SELECT
    s.id,
    s.team_id,
    s.title,
    -- The timezone dance, and the single most important line in the file:
    -- (date + time) gives a *naive* local timestamp like 2026-09-22 18:00.
    -- AT TIME ZONE 'America/Los_Angeles' interprets that wall-clock time in
    -- the club's zone and yields the true UTC instant -- correctly picking
    -- PDT or PST for that date. Never compute this in Python with a fixed
    -- UTC offset; that is the bug that fires meetings an hour late in November.
    (d.day + s.start_time_local) AT TIME ZONE s.timezone AS starts_at,
    ((d.day + s.start_time_local) AT TIME ZONE s.timezone)
        + make_interval(mins => s.duration_minutes)      AS ends_at,
    s.location
FROM meeting_series s
CROSS JOIN LATERAL (
    -- Every calendar date in the window this series is active for.
    SELECT gs::date AS day
    FROM generate_series(
        GREATEST(CURRENT_DATE, s.effective_from)::timestamp,
        LEAST(
            CURRENT_DATE + %(horizon_days)s::int,
            COALESCE(s.effective_to, CURRENT_DATE + %(horizon_days)s::int)
        )::timestamp,
        interval '1 day'
    ) AS gs
) AS d
WHERE s.is_active
  AND EXTRACT(DOW FROM d.day) = s.day_of_week
-- ON CONFLICT against a *partial* index must repeat the index predicate so
-- PostgreSQL knows which index you mean.
ON CONFLICT (series_id, starts_at) WHERE series_id IS NOT NULL DO NOTHING
RETURNING id, title, starts_at;
