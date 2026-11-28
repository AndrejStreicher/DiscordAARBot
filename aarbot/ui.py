"""The rating popup and the button that opens it."""

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING

import discord
from discord import ui

from . import texts
from .db import SaveResult
from .ratings import CATEGORIES, MAX_RATING, MIN_RATING

if TYPE_CHECKING:
    from .bot import AARBot

log = logging.getLogger(__name__)

COMMENT_MAX_LENGTH = 1000
RATE_BUTTON_ID = "aar:rate"


def _rating_options(selected: int | None) -> list[discord.SelectOption]:
    names = {MIN_RATING: texts.RATING_WORST, MAX_RATING: texts.RATING_BEST}
    return [
        discord.SelectOption(
            label=names.get(value, str(value)), value=str(value), default=value == selected
        )
        for value in range(MIN_RATING, MAX_RATING + 1)
    ]


async def reply_error(interaction: discord.Interaction) -> None:
    """Tell the user something failed, whether or not we already responded."""
    try:
        if interaction.response.is_done():
            await interaction.followup.send(texts.UNEXPECTED_ERROR, ephemeral=True)
        else:
            await interaction.response.send_message(texts.UNEXPECTED_ERROR, ephemeral=True)
    except discord.HTTPException:
        log.warning("Could not send an error message to the user")


class RatingModal(ui.Modal):
    """The form, prefilled when the user has already submitted."""

    def __init__(self, bot: "AARBot", thread_id: int, existing: Mapping | None = None):
        super().__init__(title=texts.FORM_TITLE)
        self.bot = bot
        self.thread_id = thread_id

        self.ratings: dict[str, ui.Select] = {}
        for category in CATEGORIES:
            select = ui.Select(
                placeholder=texts.RATING_PLACEHOLDER,
                options=_rating_options(existing[category.key] if existing else None),
            )
            self.ratings[category.key] = select
            self.add_item(
                ui.Label(text=category.label, description=category.description, component=select)
            )

        self.comment = ui.TextInput(
            style=discord.TextStyle.paragraph,
            required=False,
            max_length=COMMENT_MAX_LENGTH,
            default=(existing["comment"] or None) if existing else None,
        )
        self.add_item(
            ui.Label(
                text=texts.COMMENT_LABEL,
                description=texts.COMMENT_DESCRIPTION,
                component=self.comment,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        result = self.bot.db.save_submission(
            self.thread_id,
            interaction.user.id,
            interaction.user.display_name,
            {key: int(select.values[0]) for key, select in self.ratings.items()},
            self.comment.value.strip(),
        )
        if result is SaveResult.CLOSED:
            message = texts.CLOSED
        else:
            message = texts.SAVED if result is SaveResult.CREATED else texts.UPDATED
            log.info("Submission %s in thread %s", result.value, self.thread_id)
        await interaction.response.send_message(message, ephemeral=True)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error("Submitting the form failed", exc_info=error)
        await reply_error(interaction)


class RateView(ui.View):
    """The button in a mission thread. Persistent: it keeps working after restarts."""

    def __init__(self, bot: "AARBot"):
        super().__init__(timeout=None)
        self.bot = bot

    @ui.button(
        label=texts.RATE_BUTTON, style=discord.ButtonStyle.primary, custom_id=RATE_BUTTON_ID
    )
    async def rate(self, interaction: discord.Interaction, button: ui.Button) -> None:
        await self.bot.open_form(interaction)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception, item: ui.Item
    ) -> None:
        log.error("Opening the form failed", exc_info=error)
        await reply_error(interaction)
