-- Applied by db/migrate.py, which wraps this file in a single transaction.
-- If you run it by hand, use:  psql -1 -f <this file>   (-1 = one transaction).
--
-- 003_simplify_member_teams.sql
-- Drop joined_on and left_on from member_teams.
--
-- Why: the club has no access to Discord's full audit log, so every backfilled
-- join date would be "the day we typed the data in". A column that is always
-- wrong is worse than no column, because every later query silently trusts it
-- and no one remembers the values were invented.
--
-- What this costs: member_teams becomes CURRENT STATE ONLY. Someone leaving a
-- team is now a DELETE, and that DELETE leaves no trace. Team history has to
-- come from roster_snapshots instead -- which records what was observed to be
-- true each time it runs, rather than what someone asserted after the fact.
-- That is the better source anyway; it just has to actually be written to.

-- Dropping the columns would take these with them automatically, since both
-- depend on left_on. Doing it explicitly keeps the intent readable in the diff.
DROP INDEX IF EXISTS member_teams_one_active_membership;

ALTER TABLE member_teams
    DROP COLUMN joined_on,
    DROP COLUMN left_on;

-- With no "currently active" concept left, the rule is simply one row per
-- person per team -- which a plain unique constraint says directly.
ALTER TABLE member_teams
    ADD CONSTRAINT member_teams_member_team_unique UNIQUE (member_id, team_id);
