"""The Discord client: slash commands, thread prompts and report publishing."""

import asyncio
import logging

import discord
from discord import app_commands

from . import openrouter, ratings, report, texts
from .config import Config
from .db import Database
from .ui import RateView, RatingModal, reply_error

log = logging.getLogger(__name__)

# Discord refuses bot messages in a new forum post until its first message exists.
PROMPT_RETRY_DELAYS = (1, 3, 10, 30)
_STARTER_MESSAGE_MISSING = 40058


class AARBot(discord.Client):
    def __init__(self, config: Config, db: Database):
        # Only the non-privileged "guilds" intent is needed.
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.db = db
        self.tree = app_commands.CommandTree(self)
        # Threads whose report is being built right now. Empty after a restart,
        # so an interrupted summary can simply be run again.
        self._summarizing: set[int] = set()
        self._register_commands()

    def _register_commands(self) -> None:
        for name, description, callback in (
            ("aar", texts.CMD_AAR, self.open_form),
            ("aar-summary", texts.CMD_SUMMARY, self.summarize_mission),
            ("aar-reopen", texts.CMD_REOPEN, self.reopen_mission),
        ):
            self.tree.add_command(self._command(name, description, callback))
        self.tree.error(self._on_command_error)

    @staticmethod
    def _command(name, description, callback) -> app_commands.Command:
        async def run(interaction: discord.Interaction) -> None:
            await callback(interaction)

        return app_commands.Command(name=name, description=description, callback=run)

    async def setup_hook(self) -> None:
        self.add_view(RateView(self))
        try:
            channel = await self.fetch_channel(self.config.forum_channel_id)
        except (discord.NotFound, discord.Forbidden) as error:
            raise RuntimeError(
                "Cannot access AAR_FORUM_CHANNEL_ID. Check the ID, that the bot was "
                "invited, and that it can view the channel."
            ) from error
        if not isinstance(channel, discord.ForumChannel):
            raise RuntimeError("AAR_FORUM_CHANNEL_ID does not point to a forum channel")

        # Commands registered to one server appear immediately.
        guild = discord.Object(id=channel.guild.id)
        self.tree.copy_global_to(guild=guild)
        try:
            synced = await self.tree.sync(guild=guild)
        except discord.Forbidden as error:
            raise RuntimeError(
                "Cannot register slash commands. Invite the bot again with the "
                "applications.commands scope."
            ) from error
        log.info("Synced %d slash commands", len(synced))

    async def on_ready(self) -> None:
        log.info("Logged in as %s", self.user)
        if not self.config.ai_enabled:
            log.warning("OpenRouter is not configured: reports will have no AI analysis")

    # Helpers

    def _mission_thread(self, interaction: discord.Interaction) -> discord.Thread | None:
        channel = interaction.channel
        if isinstance(channel, discord.Thread) and channel.parent_id == self.config.forum_channel_id:
            return channel
        return None

    def _is_manager(self, interaction: discord.Interaction) -> bool:
        if interaction.permissions.administrator:
            return True
        role_id = self.config.manager_role_id
        user = interaction.user
        return (
            role_id is not None
            and isinstance(user, discord.Member)
            and user.get_role(role_id) is not None
        )

    def _register_mission(self, thread: discord.Thread):
        return self.db.ensure_mission(thread.id, thread.parent_id, thread.name)

    @staticmethod
    async def _tell(interaction: discord.Interaction, message: str) -> None:
        await interaction.response.send_message(message, ephemeral=True)

    # New mission threads

    async def on_thread_create(self, thread: discord.Thread) -> None:
        if thread.parent_id != self.config.forum_channel_id:
            return
        if self._register_mission(thread)["prompt_posted_at"]:
            return
        await self.post_prompt(thread)

    async def post_prompt(self, thread: discord.Thread, sleep=asyncio.sleep) -> None:
        content = texts.PROMPT
        mentions = discord.AllowedMentions.none()
        if self.config.ping_role_id is not None:
            content = f"<@&{self.config.ping_role_id}>\n{content}"
            mentions.roles = [discord.Object(id=self.config.ping_role_id)]

        for delay in (*PROMPT_RETRY_DELAYS, None):
            try:
                await thread.send(content, view=RateView(self), allowed_mentions=mentions)
            except discord.HTTPException as error:
                if error.code == _STARTER_MESSAGE_MISSING and delay is not None:
                    await sleep(delay)
                    continue
                log.error("Could not post the rating button in thread %s: %s", thread.id, error)
                return
            self.db.mark_prompt_posted(thread.id)
            return

    # /aar and the button

    async def open_form(self, interaction: discord.Interaction) -> None:
        thread = self._mission_thread(interaction)
        if thread is None:
            await self._tell(interaction, texts.WRONG_PLACE)
            return
        if self._register_mission(thread)["status"] != "open":
            await self._tell(interaction, texts.CLOSED)
            return
        existing = self.db.get_submission(thread.id, interaction.user.id)
        await interaction.response.send_modal(RatingModal(self, thread.id, existing))

    # /aar-summary

    async def summarize_mission(self, interaction: discord.Interaction) -> None:
        thread = self._mission_thread(interaction)
        if thread is None:
            await self._tell(interaction, texts.WRONG_PLACE)
            return
        if not self._is_manager(interaction):
            await self._tell(interaction, texts.NOT_ALLOWED)
            return
        mission = self._register_mission(thread)
        if thread.id in self._summarizing:
            await self._tell(interaction, texts.SUMMARY_RUNNING)
            return
        # A closed mission without a posted report was interrupted: allow a retry.
        if mission["status"] == "closed" and mission["report_posted_at"]:
            await self._tell(interaction, texts.ALREADY_SUMMARIZED)
            return
        if not self.db.list_submissions(thread.id):
            await self._tell(interaction, texts.NO_SUBMISSIONS)
            return

        # Claim and close before the first await, so nothing can slip in between.
        self._summarizing.add(thread.id)
        try:
            self.db.close_mission(thread.id)
            submissions = self.db.list_submissions(thread.id)
            await interaction.response.defer(ephemeral=True, thinking=True)
            embeds = await self.build_report(thread.name, submissions)
            try:
                for embed in embeds:
                    await thread.send(embed=embed)
            except discord.HTTPException as error:
                log.error("Could not post the report in thread %s: %s", thread.id, error)
                result = texts.SUMMARY_POST_FAILED
            else:
                self.db.mark_report_posted(thread.id)
                log.info("Report posted in thread %s", thread.id)
                result = texts.SUMMARY_DONE
            await interaction.followup.send(result, ephemeral=True)
        finally:
            self._summarizing.discard(thread.id)

    async def build_report(self, title: str, submissions) -> list[discord.Embed]:
        embeds = [report.statistics_embed(title, ratings.calculate(submissions))]
        comments = [s["comment"] for s in submissions if s["comment"]]
        if not comments:
            return [*embeds, report.notice_embed(texts.NO_COMMENTS)]
        embeds.extend(await self._analysis_embeds(comments))
        return [*embeds, *report.comment_embeds(submissions)]

    async def _analysis_embeds(self, comments: list[str]) -> list[discord.Embed]:
        """Never raises: the numbers must be published even if the AI fails."""
        if not self.config.ai_enabled:
            log.warning("Skipping AI analysis: OpenRouter is not configured")
            return [report.notice_embed(texts.AI_FAILED)]
        try:
            analysis = await openrouter.summarize(
                comments,
                api_key=self.config.openrouter_api_key,
                model=self.config.openrouter_model,
                base_url=self.config.openrouter_base_url,
            )
        except openrouter.SummaryError as error:
            log.error("AI analysis failed: %s", error)
            return [report.notice_embed(texts.AI_FAILED)]
        except Exception as error:
            # Log the type only: the details of an unknown error may contain secrets.
            log.error("AI analysis failed unexpectedly: %s", type(error).__name__)
            return [report.notice_embed(texts.AI_FAILED)]
        if len(comments) < 2:
            analysis.themes.clear()  # one comment cannot show a recurring theme
        return report.analysis_embeds(analysis)

    # /aar-reopen

    async def reopen_mission(self, interaction: discord.Interaction) -> None:
        thread = self._mission_thread(interaction)
        if thread is None:
            await self._tell(interaction, texts.WRONG_PLACE)
            return
        if not self._is_manager(interaction):
            await self._tell(interaction, texts.NOT_ALLOWED)
            return
        if thread.id in self._summarizing:
            await self._tell(interaction, texts.SUMMARY_RUNNING)
            return
        if not self.db.reopen_mission(thread.id):
            await self._tell(interaction, texts.NOT_CLOSED)
            return
        log.info("Thread %s reopened", thread.id)
        await self._tell(interaction, texts.REOPENED)

    async def _on_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        log.error("Slash command failed", exc_info=error)
        await reply_error(interaction)
