-- Meeting reminders that should go out right now and have not gone out yet.
-- Run this on a tick (every minute or two); it returns only new work.
--
-- Two independent layers protect against double-sends:
--   1. the NOT EXISTS below, which keeps this query from *selecting* work
--      that is already done -- cheap, and keeps the result set clean;
--   2. the unique index notifications_reminder_once, which makes a duplicate
--      insert *impossible* even if two bot instances run this at once.
-- Layer 1 is an optimisation. Layer 2 is the guarantee. Keep both.

SELECT
    o.id            AS occurrence_id,
    o.title,
    o.starts_at,
    o.location,
    t.id            AS team_id,
    t.name          AS team_name,
    t.discord_channel_id,
    t.discord_role_id,
    r.lead_time_minutes,
    r.post_to_channel,
    r.send_dm
FROM meeting_occurrences o
JOIN teams t
    ON t.id = o.team_id
JOIN reminder_rules r
    ON r.is_active
   AND (r.series_id = o.series_id OR r.team_id = o.team_id)
WHERE o.status = 'scheduled'
  AND o.starts_at > now()
  -- The reminder window has opened: we are now within lead_time of the start.
  AND o.starts_at - make_interval(mins => r.lead_time_minutes) <= now()
  AND (
        -- A channel rule stops being returned once its post has gone out.
        (r.post_to_channel AND NOT EXISTS (
              SELECT 1
              FROM notifications n
              WHERE n.kind              = 'meeting_reminder'
                AND n.occurrence_id     = o.id
                AND n.lead_time_minutes = r.lead_time_minutes
                AND n.delivery          = 'channel'
         ))
        -- A DM rule keeps being returned. SQL cannot know who currently holds
        -- the Discord role, so per-member dedupe happens at claim time via the
        -- unique index instead. The cost is a few wasted INSERTs per tick.
     OR r.send_dm
  )
ORDER BY o.starts_at;
