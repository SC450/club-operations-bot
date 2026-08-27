# Imports
import asyncio
import logging
import sys
import random
from datetime import time as clock_time
from zoneinfo import ZoneInfo
import discord
from discord.ext import commands, tasks
from bot import db, rollcall, sync
from bot.config import (
    BOT_ACTIVITIES,
    CLUB_TIMEZONE,
    ENVIRONMENT,
    DISCORD_GUILD_ID,
    DISCORD_TOKEN,
    GENERAL_CHANNEL_ID,
)

# Bot intents
intents = discord.Intents.default()
intents.members = True

# Midnight in the club's timezone, not the server's. A host in UTC would
# otherwise wish people happy birthday at 5pm the day before.
MIDNIGHT = clock_time(hour=0, minute=0, tzinfo=ZoneInfo(CLUB_TIMEZONE))

# A Bot subclass that opens the database pool on startup and closes it on shutdown
class ClubOpsBot(commands.Bot):
    """A Bot that opens the database pool on startup and closes it on shutdown."""

    async def setup_hook(self) -> None:
        # Runs after login but before on_ready, inside the event loop
        await db.pool.open()

        # Register /rollcall, then publish the command tree to the guild.
        # Guild-scoped syncing is near-instant; a global sync can take an hour
        # to propagate, which makes testing slash commands miserable.
        rollcall.setup(self)
        guild = discord.Object(id=DISCORD_GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

        # Start the background loops
        reminder_tick.start()
        birthday_tick.start()
        update_status_tick.start()

    async def close(self) -> None:
        await db.pool.close()
        await super().close()

bot = ClubOpsBot(command_prefix="!", intents=intents)

@bot.event
async def on_ready() -> None:
    print(f"{bot.user} has connected to Discord!")

    for title, starts_at in await db.upcoming_meetings():
        print(title, starts_at)

# Reminder loop
def reminder_text(row: dict, mention_role: bool = False) -> str:
    """The message body.

    mention_role prepends a role ping, which is what makes the channel post
    actually notify people. DMs pass False -- the recipient is already the
    audience, and a role ping renders as raw <@&...> text outside a guild.
    """
    unix = int(row["starts_at"].timestamp())
    where = f" in {row['location']}" if row["location"] else ""

    # <@&ID> is the role-mention form. <@ID> would be a user, <#ID> a channel.
    ping = ""
    if mention_role and row["discord_role_id"]:
        ping = f"<@&{row['discord_role_id']}> "

    return (
        f"{ping}\U0001F514 **{row['title']}** starts <t:{unix}:R>"
        f" \u2014 <t:{unix}:F>{where}."
    )


async def send_channel_reminder(row: dict) -> None:
    """Post one reminder into the team's channel. At most once, ever."""
    notification_id = await db.claim_reminder(
        row["occurrence_id"],
        row["team_id"],
        row["lead_time_minutes"],
        delivery="channel",
        discord_channel_id=row["discord_channel_id"],
    )
    if notification_id is None:
        return  # already posted by an earlier tick

    channel = bot.get_channel(row["discord_channel_id"])
    if channel is None:
        channel = await bot.fetch_channel(row["discord_channel_id"])

    # Permit exactly one role ping and nothing else. Meeting titles and
    # locations come out of the database, so without this a meeting named
    # "@everyone sync" would ping the whole server. Whitelisting the one role
    # we mean makes the message content unable to widen its own audience.
    allowed = discord.AllowedMentions(
        everyone=False,
        users=False,
        roles=[discord.Object(id=row["discord_role_id"])] if row["discord_role_id"] else False,
    )

    try:
        message = await channel.send(  # type: ignore[union-attr]
            reminder_text(row, mention_role=True),
            allowed_mentions=allowed,
        )
        await db.mark_sent(notification_id, message.id)
    except discord.DiscordException as exc:
        await db.mark_failed(notification_id, str(exc))


async def send_dm_reminders(row: dict) -> None:
    """DM everyone holding the team's role. At most once per person, ever."""
    guild = bot.get_guild(DISCORD_GUILD_ID)
    if guild is None:
        logging.warning("guild %s not in cache", DISCORD_GUILD_ID)
        return

    role = guild.get_role(row["discord_role_id"])
    if role is None:
        logging.warning("role %s not found", row["discord_role_id"])
        return

    # role.members is only populated because intents.members is on. Without
    # that intent this list is silently empty and nobody is ever DM'd.
    people = [m for m in role.members if not m.bot]

    known = await db.member_ids_by_discord_id([p.id for p in people])

    content = reminder_text(row)

    for person in people:
        member_id = known.get(person.id)
        if member_id is None:
            # On the role, but not registered in our members table. Skip
            # rather than guess -- a DM claim without a member_id would
            # collide with every other DM for this meeting.
            continue

        notification_id = await db.claim_reminder(
            row["occurrence_id"],
            row["team_id"],
            row["lead_time_minutes"],
            delivery="dm",
            member_id=member_id,
        )
        if notification_id is None:
            continue  # this person already got it

        try:
            message = await person.send(content)
            await db.mark_sent(notification_id, message.id)
        except discord.Forbidden:
            # Their privacy settings block DMs from server members. Normal,
            # not an error worth crashing over -- but worth recording.
            await db.mark_failed(notification_id, "recipient has DMs closed")
        except discord.DiscordException as exc:
            await db.mark_failed(notification_id, str(exc))

        await asyncio.sleep(1)


@tasks.loop(seconds=60)
async def reminder_tick() -> None:
    """Send any reminders that are due. Runs once a minute, forever.

    The body is wrapped in try/except because an exception that escapes a
    tasks.loop kills it permanently and silently.
    """
    try:
        for row in await db.due_reminders():
            # A rule can be channel-only, DM-only, or both -- so these are two
            # independent ifs, not if/else.
            if row["post_to_channel"]:
                await send_channel_reminder(row)
            if row["send_dm"]:
                await send_dm_reminders(row)

    except Exception:
        logging.exception("reminder_tick failed")


@reminder_tick.before_loop
async def before_reminder_tick() -> None:
    """Hold the loop until the bot is connected and its caches are warm."""
    await bot.wait_until_ready()

# discord.py types Loop.error as (self, error) for the in-a-cog case. At module
# level it is called with just the exception -- see the error() docstring -- so the
# signature below is right and the annotation is what is wrong.
@reminder_tick.error  # type: ignore[arg-type]
async def reminder_tick_error(error: BaseException) -> None:
    """Last-resort handler so a dead loop is at least a loud dead loop."""
    logging.exception("reminder_tick died", exc_info=error)


# Update bot status periodically (visual effect for fun)
@tasks.loop(minutes=15)
async def update_status_tick() -> None:
    game = random.choice(BOT_ACTIVITIES)
    await bot.change_presence(activity=discord.Game(name=game))


@update_status_tick.before_loop
async def before_update_status_tick() -> None:
    """Wait for the gateway before touching presence.

    tasks.loop runs its first iteration the moment start() is called, and
    start() happens in setup_hook -- after login but BEFORE the websocket
    exists. change_presence goes straight to self.ws, which is still None at
    that point, so the first iteration raises AttributeError and the loop
    stops for good.
    """
    await bot.wait_until_ready()


@update_status_tick.error  # type: ignore[arg-type]
async def update_status_tick_error(error: BaseException) -> None:
    logging.exception("update_status_tick died", exc_info=error)

# ---------------------------------------------------------------------------
# Owner reporting
# ---------------------------------------------------------------------------

DISCORD_MESSAGE_LIMIT = 2000


async def dm_owner(text: str) -> None:
    """Send the bot's owner a message. Best effort -- never raises.

    Uses the application owner rather than a configured id, so there is one
    less thing to set up and one less thing to get wrong.
    """
    try:
        app = await bot.application_info()

        # A solo app has .owner; a team-owned app has .team.owner_id instead.
        # TeamMember is not messageable, so go through the id either way.
        owner_id = app.owner.id if app.owner else None
        if owner_id is None and app.team is not None:
            owner_id = app.team.owner_id
        if owner_id is None:
            logging.warning("no application owner to report to")
            return

        owner = bot.get_user(owner_id) or await bot.fetch_user(owner_id)

        if len(text) > DISCORD_MESSAGE_LIMIT:
            text = text[: DISCORD_MESSAGE_LIMIT - 20] + "\n... (truncated)"
        await owner.send(text)
    except Exception:
        # A failed report must never take down the thing it was reporting on.
        logging.exception("could not DM the owner")


# ---------------------------------------------------------------------------
# Google Sheets sync
# ---------------------------------------------------------------------------

async def run_birthday_sync() -> None:
    """Pull the birthday sheet, and report anything that did not land.

    Silence means everything synced. You only hear about it when a row needs
    a human -- otherwise the rejects table quietly fills up and nobody looks.
    """
    try:
        result = await sync.sync_birthdays()
    except Exception as exc:
        await dm_owner(f"\u26A0\uFE0F Birthday sync FAILED: {exc}")
        raise

    if not result["rejected"]:
        logging.info(
            "birthday sync ok: read %s, updated %s",
            result["read"], result["upserted"],
        )
        return

    rejects = await db.sync_rejects_for_run(result["run_id"])
    lines = "\n".join(f"  row {n}: {reason}" for n, reason in rejects)
    more = ""
    if result["rejected"] > len(rejects):
        more = f"\n  ... and {result['rejected'] - len(rejects)} more"

    await dm_owner(
        f"\U0001F4CB Birthday sync #{result['run_id']}: "
        f"read {result['read']}, updated {result['upserted']}, "
        f"**{result['rejected']} rejected**\n"
        f"```\n{lines}{more}\n```"
    )


# ---------------------------------------------------------------------------
# Roster snapshots
# ---------------------------------------------------------------------------

async def record_roster_snapshot() -> None:
    """Record who currently holds which team role, as observed in Discord.

    Discord is the source of truth here, not member_teams: officers add and
    remove roles there constantly and tell nobody. A snapshot captures what was
    actually true today, which is the only honest basis for "who joined this
    quarter" once member_teams stopped carrying dates.
    """
    if await db.roster_snapshot_taken_today(CLUB_TIMEZONE):
        return

    guild = bot.get_guild(DISCORD_GUILD_ID)
    if guild is None:
        logging.warning("guild %s not in cache; skipping roster snapshot", DISCORD_GUILD_ID)
        return

    teams = await db.teams_with_roles()
    members = await db.active_members()
    by_discord_id = {m["discord_user_id"]: m for m in members}

    entries: list[dict] = []
    on_a_team: set[int] = set()

    for team in teams:
        role = guild.get_role(team["discord_role_id"])
        if role is None:
            logging.warning("role %s for team %s not found", team["discord_role_id"], team["slug"])
            continue

        for person in role.members:
            if person.bot:
                continue
            member = by_discord_id.get(person.id)
            if member is None:
                continue  # in Discord but not registered with the bot
            entries.append(
                {
                    "member_id": member["id"],
                    "team_id": team["id"],
                    "is_officer": member["is_officer"],
                }
            )
            on_a_team.add(member["id"])

    # Registered members still in the server but holding no team role. Recording
    # them with team_id NULL is what makes "left a team" distinguishable from
    # "left the club" when two snapshots are compared.
    for member in members:
        if member["id"] in on_a_team:
            continue
        if guild.get_member(member["discord_user_id"]) is None:
            continue  # no longer in the server at all
        entries.append(
            {"member_id": member["id"], "team_id": None, "is_officer": member["is_officer"]}
        )

    if not entries:
        # Almost certainly a cold member cache rather than an empty club. A
        # snapshot of nobody would read later as the day everyone quit, so
        # write nothing and try again tomorrow.
        logging.warning("roster snapshot produced no rows; not writing one")
        return

    snapshot_id, written = await db.write_roster_snapshot(entries)
    logging.info("roster snapshot %s: %s rows across %s teams", snapshot_id, written, len(teams))


# ---------------------------------------------------------------------------
# Birthdays
# ---------------------------------------------------------------------------

async def send_birthday_messages() -> None:
    """Wish everyone whose birthday is today. At most once per person per year."""
    people = await db.todays_birthdays()
    if not people:
        return

    channel = bot.get_channel(GENERAL_CHANNEL_ID)
    if channel is None:
        channel = await bot.fetch_channel(GENERAL_CHANNEL_ID)

    for person in people:
        notification_id = await db.claim_birthday(
            person["member_id"],
            person["birthday_year"],
            GENERAL_CHANNEL_ID,
        )
        if notification_id is None:
            continue  # already wished this year

        content = (
            f"\U0001F382 Happy birthday, <@{person['discord_user_id']}>!"
        )
        # Ping the birthday person and nobody else, whatever their display
        # name happens to contain.
        allowed = discord.AllowedMentions(
            everyone=False,
            roles=False,
            users=[discord.Object(id=person["discord_user_id"])],
        )

        try:
            message = await channel.send(content, allowed_mentions=allowed)  # type: ignore[union-attr]
            await db.mark_sent(notification_id, message.id)
        except discord.DiscordException as exc:
            await db.mark_failed(notification_id, str(exc))

        await asyncio.sleep(1)


async def run_daily_jobs() -> None:
    """Refresh from the spreadsheet, then wish today's birthdays.

    Order matters: a birthday added to the sheet today has to be in the
    database before the messages go out, or it waits a whole year.

    The two are separately guarded so a Google outage cannot stop the birthday
    messages -- the database already holds yesterday's copy of the sheet, which
    is good enough to wish someone happy birthday with.
    """
    try:
        await run_birthday_sync()
    except Exception:
        logging.exception("sync failed; continuing to birthday messages anyway")

    try:
        await send_birthday_messages()
    except Exception:
        logging.exception("birthday messages failed")

    try:
        await record_roster_snapshot()
    except Exception:
        logging.exception("roster snapshot failed")


@tasks.loop(time=MIDNIGHT)
async def birthday_tick() -> None:
    """Fires once a day at midnight club time."""
    await run_daily_jobs()


@birthday_tick.before_loop
async def before_birthday_tick() -> None:
    await bot.wait_until_ready()

    # Catch-up run. tasks.loop(time=...) waits for the NEXT occurrence, so a
    # bot that was offline at midnight would skip the day entirely -- and by
    # tomorrow's tick it is no longer that person's birthday. Safe to run at
    # any hour: claim_birthday skips anyone already wished this year, and the
    # sync is idempotent by nature (it overwrites the same columns).
    await run_daily_jobs()


# Same discord.py typing gap as reminder_tick.error above.
@birthday_tick.error  # type: ignore[arg-type]
async def birthday_tick_error(error: BaseException) -> None:
    logging.exception("birthday_tick died", exc_info=error)


def main() -> None:
    # A container filesystem is thrown away on every restart, so production
    # logs to stdout where the hosting platform collects them. Locally a file
    # is easier to grep.
    if ENVIRONMENT == "production":
        handler: logging.Handler = logging.StreamHandler(sys.stdout)
    else:
        handler = logging.FileHandler(filename="discord.log", encoding="utf-8", mode="w")

    bot.run(DISCORD_TOKEN, log_handler=handler, log_level=logging.INFO)

if __name__ == "__main__":
    main()
