"""The /rollcall slash command: log meeting attendance from an ephemeral form.

Flow:
    /rollcall  ->  pick a meeting  ->  tick who was there  ->  Submit

Re-running it on a meeting that already has attendance reopens the form with
the present people pre-ticked, so correcting a roll call is the same action as
taking one. That is the whole reason the form writes full state rather than a
delta.

Fill-in convention: `...` marks a Python blank.
"""

from __future__ import annotations

import logging

import discord
from discord import app_commands, ui
from discord.ext import commands

from bot import db
from bot.config import CLUB_TIMEZONE

# Discord allows at most 25 options per select and 5 rows per view, so a team
# of up to 125 fits by chunking. Your largest team is 11.
OPTIONS_PER_SELECT = 25
MAX_SELECTS = 4  # the 5th row is reserved for the Submit button

FORM_TIMEOUT_SECONDS = 300


# ---------------------------------------------------------------------------
# Step 2: who was there
# ---------------------------------------------------------------------------

class MemberChunkSelect(ui.Select):
    """One page of up to 25 members. Several of these share one AttendanceView."""

    def __init__(self, view_owner: AttendanceView, members: list[dict], page: int):
        self.view_owner = view_owner

        options = [discord.SelectOption(
            label=m["display_name"],
            value=str(m["id"]),
            default=m["id"] in view_owner.selected
            ) for m in members]

        super().__init__(
            placeholder=f"Who attended? (page {page + 1})",
            min_values=0,
            max_values=len(members),
            options=options,
            row=page,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        # Discord reports only THIS select's current choices, so reconcile just
        # the ids this page owns and leave the other pages' state alone.
        page_ids = {int(option.value) for option in self.options}
        chosen = {int(value) for value in self.values}

        self.view_owner.selected -= page_ids
        self.view_owner.selected |= chosen

        # Nothing visible changes yet; acknowledge so Discord does not time out.
        await interaction.response.defer()


class AttendanceView(ui.View):
    """Holds the running selection and writes it when Submit is pressed."""

    def __init__(self, meeting: dict, members: list[dict], already_present: set[int],
                 recorded_by: int | None):
        super().__init__(timeout=FORM_TIMEOUT_SECONDS)
        self.meeting = meeting
        self.members = members
        self.recorded_by = recorded_by

        # Seeded from the database, NOT from the widget. A user who opens the
        # form and presses Submit without touching anything must keep the
        # existing attendance -- Discord reports no values for an untouched
        # select, so trusting the widget would silently mark everyone absent.
        self.selected: set[int] = set(already_present)

        chunks = [
            members[i:i + OPTIONS_PER_SELECT]
            for i in range(0, len(members), OPTIONS_PER_SELECT)
        ][:MAX_SELECTS]

        for page, chunk in enumerate(chunks):
            self.add_item(MemberChunkSelect(self, chunk, page))

    @ui.button(label="Submit", style=discord.ButtonStyle.success, row=4)
    async def submit(self, interaction: discord.Interaction, button: ui.Button) -> None:
        candidate_ids = [member["id"] for member in self.members]

        try:
            present, absent = await db.record_attendance(
                occurrence_id=self.meeting["id"],
                present_ids=self.selected,
                candidate_ids=candidate_ids,
                recorded_by=self.recorded_by
            )
        except Exception:
            logging.exception("failed to record attendance")
            await interaction.response.edit_message(
                content="Could not save attendance. It has been logged; try again.",
                view=None,
            )
            return

        names = ", ".join(
            m["display_name"] for m in self.members if m["id"] in self.selected
        ) or "nobody"

        await interaction.response.edit_message(
            content=(
                f"Recorded for **{self.meeting['title']}** "
                f"({self.meeting['when_local']}):\n"
                f"**{present} present**, {absent} absent\n"
                f"Present: {names}\n\n"
                f"_Run `/rollcall` again on this meeting to change it._"
            ),
            view=None,
        )
        self.stop()


# ---------------------------------------------------------------------------
# Step 1: which meeting
# ---------------------------------------------------------------------------

class MeetingSelect(ui.Select):
    def __init__(self, meetings: list[dict], recorded_by: int | None):
        self.meetings = {str(m["id"]): m for m in meetings}
        self.recorded_by = recorded_by

        options = [
            discord.SelectOption(
                label=f"{m['when_local']} - {m['title']}"[:100],
                value=str(m["id"]),
                description=(
                    f"{m['team_slug']} - {m['logged']} already logged"
                    if m["logged"] else m["team_slug"]
                )[:100],
            )
            for m in meetings
        ]
        super().__init__(placeholder="Which meeting?", options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        meeting = self.meetings[self.values[0]]

        members = await db.team_members_for_occurrence(meeting["id"])
        if not members:
            await interaction.response.edit_message(
                content=f"No members are on the **{meeting['team_slug']}** team yet.",
                view=None,
            )
            return

        already = await db.present_member_ids(meeting["id"])

        await interaction.response.edit_message(
            content=(
                f"**{meeting['title']}** - {meeting['when_local']}\n"
                f"Tick everyone who attended, then press Submit."
            ),
            view=AttendanceView(meeting, members, already, self.recorded_by),
        )


class MeetingPickerView(ui.View):
    def __init__(self, meetings: list[dict], recorded_by: int | None):
        super().__init__(timeout=FORM_TIMEOUT_SECONDS)
        self.add_item(MeetingSelect(meetings, recorded_by))


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------

def setup(bot: commands.Bot) -> None:
    """Register /rollcall on the bot's command tree."""

    @bot.tree.command(name="rollcall", description="Log attendance for a meeting")
    @app_commands.guild_only()
    async def rollcall(interaction: discord.Interaction) -> None:
        member = await db.member_for_discord_user(interaction.user.id)

        if member is None:
            await interaction.response.send_message(
                "You are not registered with the bot, so attendance cannot be "
                "attributed to you. Ask an officer to add you.",
                ephemeral=True,
            )
            return

        if not member["is_officer"]:
            await interaction.response.send_message(
                "Only officers can record attendance.", ephemeral=True
            )
            return

        meetings = await db.meetings_for_rollcall(CLUB_TIMEZONE)
        if not meetings:
            await interaction.response.send_message(
                "No meetings in the last 30 days or the next 14.", ephemeral=True
            )
            return

        await interaction.response.send_message(
            "Pick a meeting to record attendance for.",
            view=MeetingPickerView(meetings, member["id"]),
            ephemeral=True,   # only you see this
        )
