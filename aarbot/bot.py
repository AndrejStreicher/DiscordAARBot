"""The Discord client: slash commands, thread prompts and report publishing."""

import asyncio
from contextlib import asynccontextmanager
import logging
from collections.abc import Sequence

import discord
from discord import app_commands

from . import openrouter, ratings, report, texts
from .config import Config
from .db import Database, SaveResult
from .ui import CommentModal, RateView, RatingModal, reply_error

log = logging.getLogger(__name__)

# Discord refuses bot messages in a new forum post until its first message exists.
PROMPT_RETRY_DELAYS = (1, 3, 10, 30)
_STARTER_MESSAGE_MISSING = 40058

# Only real messages are comments, not system notices such as "pinned a message".
_COMMENT_MESSAGE_TYPES = (discord.MessageType.default, discord.MessageType.reply)

# Permissions the bot needs in the forum: (discord.py flag, name shown in Discord).
REQUIRED_PERMISSIONS = (
    ("view_channel", "View Channel"),
    ("send_messages_in_threads", "Send Messages in Threads"),
    ("embed_links", "Embed Links"),
    ("read_message_history", "Read Message History"),
)


class AARBot(discord.Client):
    def __init__(self, config: Config, db: Database):
        # "guilds" for threads and commands. "message_content" (privileged) so that
        # the players' comments in a mission thread can be read at summary time.
        intents = discord.Intents.none()
        intents.guilds = True
        intents.message_content = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.db = db
        # The commands exist only inside servers, never in direct messages.
        self.tree = app_commands.CommandTree(
            self,
            allowed_contexts=app_commands.AppCommandContext(guild=True),
            allowed_installs=app_commands.AppInstallationType(guild=True),
        )
        # Threads whose report is being built right now. Empty after a restart,
        # so an interrupted summary can simply be run again.
        self._summarizing: set[int] = set()
        # Per-key locks with active waiter counts so finished entries are evicted.
        self._publishing: dict[tuple[int, int], tuple[asyncio.Lock, int]] = {}
        self._prompt_updating: dict[int, tuple[asyncio.Lock, int]] = {}
        self._removed_server_commands = False
        self._register_commands()

    @staticmethod
    @asynccontextmanager
    async def _keyed_lock(locks: dict, key):
        lock, waiters = locks.get(key, (None, 0))
        if lock is None:
            lock = asyncio.Lock()
        locks[key] = (lock, waiters + 1)
        try:
            async with lock:
                yield
        finally:
            _, remaining = locks[key]
            if remaining == 1:
                del locks[key]
            else:
                locks[key] = (lock, remaining - 1)

    def _register_commands(self) -> None:
        for name, description, callback in (
            ("aar", texts.CMD_AAR, self.open_form),
            ("aar-comment", texts.CMD_COMMENT, self.open_comment_form),
            ("aar-summary", texts.CMD_SUMMARY, self.summarize_mission),
            ("aar-reopen", texts.CMD_REOPEN, self.reopen_mission),
            ("aar-history", texts.CMD_HISTORY, self.show_history),
        ):
            self.tree.add_command(self._command(name, description, callback))
        for name, description, callback in (
            ("aar-settings", texts.CMD_SETTINGS, self.show_settings),
            ("aar-reset", texts.CMD_RESET, self.reset_settings),
        ):
            command = self._command(name, description, callback)
            command.default_permissions = discord.Permissions(administrator=True)
            self.tree.add_command(command)
        self.tree.add_command(self._setup_command())
        self.tree.error(self._on_command_error)

    @staticmethod
    def _command(name, description, callback) -> app_commands.Command:
        async def run(interaction: discord.Interaction) -> None:
            await callback(interaction)

        return app_commands.Command(name=name, description=description, callback=run)

    def _setup_command(self) -> app_commands.Command:
        @app_commands.describe(
            forum=texts.OPTION_FORUM,
            manager=texts.OPTION_MANAGER,
            report_channel=texts.OPTION_REPORT_CHANNEL,
        )
        @app_commands.default_permissions(administrator=True)
        async def run(
            interaction: discord.Interaction,
            forum: discord.ForumChannel,
            manager: discord.Role | None = None,
            report_channel: discord.TextChannel | discord.Thread | None = None,
        ) -> None:
            await self.configure(interaction, forum, manager, report_channel)

        return app_commands.Command(name="aar-setup", description=texts.CMD_SETUP, callback=run)

    async def setup_hook(self) -> None:
        self.add_view(RateView(self))
        # Global commands reach every server the bot is in, including new ones.
        try:
            synced = await self.tree.sync()
        except discord.HTTPException as error:
            log.warning("Could not sync slash commands on startup: %s", error)
        else:
            log.info("Synced %d slash commands", len(synced))

    async def on_ready(self) -> None:
        log.info(
            "Logged in as %s: in %d servers, %d set up",
            self.user,
            len(self.guilds),
            self.db.count_settings(),
        )
        if not self.config.ai_enabled:
            log.warning("OpenRouter is not configured: reports will have no AI analysis")
        if not self._removed_server_commands:
            self._removed_server_commands = True
            await self.remove_server_commands()

    async def remove_server_commands(self) -> None:
        """Delete commands registered to a single server by an earlier version.

        They would otherwise appear next to the global ones as duplicates.
        """
        for guild in self.guilds:
            try:
                if await self.tree.fetch_commands(guild=guild):
                    await self.tree.sync(guild=guild)  # the tree has none: removes them
                    log.info("Removed old server-only commands in %s", guild.id)
            except discord.HTTPException as error:
                log.warning("Could not check old commands in %s: %s", guild.id, error)

    # Helpers

    async def _mission_context(self, interaction: discord.Interaction):
        """Return the mission thread and server settings, or explain why not."""
        settings = self.db.get_settings(interaction.guild_id)
        if settings is None:
            await self._tell(interaction, texts.NOT_SET_UP)
            return None
        channel = interaction.channel
        if (
            isinstance(channel, discord.Thread)
            and channel.parent_id == settings["forum_channel_id"]
        ):
            return channel, settings
        await self._tell(interaction, texts.WRONG_PLACE)
        return None

    @staticmethod
    def _is_manager(interaction: discord.Interaction, settings) -> bool:
        if interaction.permissions.administrator:
            return True
        role_id = settings["manager_role_id"]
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
        settings = self.db.get_settings(thread.guild.id)
        if settings is None or thread.parent_id != settings["forum_channel_id"]:
            return
        if self._register_mission(thread)["prompt_posted_at"]:
            return
        await self.post_prompt(thread)

    @staticmethod
    def _prompt_content(rating_count: int = 0) -> str:
        if rating_count > 0:
            return f"{texts.PROMPT}\n\n{texts.PROMPT_RATING_COUNT.format(count=rating_count)}"
        return texts.PROMPT

    async def post_prompt(self, thread: discord.Thread, sleep=asyncio.sleep) -> None:
        content = self._prompt_content()
        mentions = discord.AllowedMentions.none()

        for delay in (*PROMPT_RETRY_DELAYS, None):
            try:
                sent = await thread.send(content, view=RateView(self), allowed_mentions=mentions)
            except discord.HTTPException as error:
                if error.code == _STARTER_MESSAGE_MISSING and delay is not None:
                    await sleep(delay)
                    continue
                log.error("Could not post the rating button in thread %s: %s", thread.id, error)
                return
            self.db.mark_prompt_posted(thread.id, sent.id if sent is not None else None)
            return

    async def _update_prompt_count(self, thread: discord.Thread) -> None:
        """Refresh the unique-player rating count on the thread's prompt message."""
        async with self._keyed_lock(self._prompt_updating, thread.id):
            mission = self.db.get_mission(thread.id)
            if mission is None or mission["prompt_message_id"] is None:
                return
            content = self._prompt_content(self.db.count_submissions(thread.id))
            try:
                await thread.get_partial_message(mission["prompt_message_id"]).edit(
                    content=content, allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException as error:
                log.warning("Could not update rating count in thread %s: %s", thread.id, error)

    # /aar and the button

    async def open_form(self, interaction: discord.Interaction) -> None:
        context = await self._mission_context(interaction)
        if context is None:
            return
        thread, _ = context
        if self._register_mission(thread)["status"] != "open":
            await self._tell(interaction, texts.CLOSED)
            return
        existing = self.db.get_submission(thread.id, interaction.user.id)
        await interaction.response.send_modal(RatingModal(self, thread.id, existing))

    async def open_comment_form(self, interaction: discord.Interaction) -> None:
        context = await self._mission_context(interaction)
        if context is None:
            return
        thread, _ = context
        if self._register_mission(thread)["status"] != "open":
            await self._tell(interaction, texts.CLOSED)
            return
        await interaction.response.send_modal(CommentModal(self, thread.id))

    # Submitting a comment

    async def submit_comment(
        self,
        interaction: discord.Interaction,
        thread_id: int,
        content: str,
    ) -> None:
        """Store an anonymous comment (with author in DB) and post it anonymously."""
        text = content.strip()
        if not text:
            await self._tell(interaction, texts.COMMENT_EMPTY)
            return
        user = interaction.user
        comment_id = self.db.save_comment(thread_id, user.id, user.display_name, text)
        if comment_id is None:
            await self._tell(interaction, texts.CLOSED)
            return
        log.info("Anonymous comment saved in thread %s", thread_id)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            sent = await interaction.channel.send(embed=report.anonymous_comment_embed(text))
        except discord.HTTPException as error:
            log.error("Could not post anonymous comment in thread %s: %s", thread_id, error)
            await interaction.followup.send(texts.COMMENT_SAVED_NOT_POSTED, ephemeral=True)
            return
        self.db.mark_comment_published(comment_id, sent.id)
        await interaction.followup.send(texts.COMMENT_SAVED, ephemeral=True)

    # Submitting the form

    async def submit(
        self,
        interaction: discord.Interaction,
        thread_id: int,
        scores: dict[str, int],
    ) -> None:
        """Save a rating and post it in the mission thread."""
        user = interaction.user
        result = self.db.save_submission(thread_id, user.id, user.display_name, scores)
        if result is SaveResult.CLOSED:
            await self._tell(interaction, texts.CLOSED)
            return
        log.info("Submission %s in thread %s", result.value, thread_id)
        # Posting may take longer than the three seconds Discord allows for a reply.
        await interaction.response.defer(ephemeral=True, thinking=True)
        if await self._publish_submission(interaction.channel, user):
            message = texts.SAVED if result is SaveResult.CREATED else texts.UPDATED
        else:
            message = texts.SAVED_NOT_POSTED
        if result is SaveResult.CREATED:
            await self._update_prompt_count(interaction.channel)
        await interaction.followup.send(message, ephemeral=True)

    async def _publish_submission(self, thread: discord.Thread, user: discord.Member) -> bool:
        """Create the user's public post, or edit it if there already is one."""
        async with self._keyed_lock(self._publishing, (thread.id, user.id)):
            submission = self.db.get_submission(thread.id, user.id)
            embed = report.submission_embed(submission)
            message_id = submission["message_id"]
            try:
                if message_id is not None:
                    try:
                        await thread.get_partial_message(message_id).edit(embed=embed)
                    except discord.NotFound:
                        message_id = None  # somebody deleted the post: send a new one
                if message_id is None:
                    message_id = (await thread.send(embed=embed)).id
            except discord.HTTPException as error:
                log.error("Could not post a rating in thread %s: %s", thread.id, error)
                return False
            self.db.mark_published(thread.id, user.id, message_id)
            return True

    # /aar-summary

    async def summarize_mission(self, interaction: discord.Interaction) -> None:
        context = await self._mission_context(interaction)
        if context is None:
            return
        thread, settings = context
        if not self._is_manager(interaction, settings):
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
            stored_comments = self.db.list_comments(thread.id)
            thread_comments_by_author: dict[int, list[str]] = {}
            unreadable = False
            try:
                thread_comments_by_author = await self._thread_comments_by_author(thread)
            except discord.HTTPException as error:
                log.error("Could not read the comments in thread %s: %s", thread.id, error)
                unreadable = True
            grouped_comments = self._merge_comments(stored_comments, thread_comments_by_author)
            embeds = await self.build_report(
                thread.name, submissions, grouped_comments, comments_unreadable=unreadable
            )
            old_channel_id, old_report_ids = self.db.get_report_target(thread.id)
            report_channel_id = settings["report_channel_id"]
            if report_channel_id is not None:
                target = await self._resolve_channel(interaction.guild, report_channel_id)
                if target is None:
                    log.error("Configured report channel %s not found", report_channel_id)
                    await interaction.followup.send(texts.SUMMARY_POST_FAILED, ephemeral=True)
                    return
                new_report_ids: list[int] = []
                try:
                    for embed in embeds:
                        new_report_ids.append((await target.send(embed=embed)).id)
                except discord.HTTPException as error:
                    log.error("Could not post the report in channel %s: %s", target.id, error)
                    await interaction.followup.send(texts.SUMMARY_POST_FAILED, ephemeral=True)
                    return
                if old_report_ids:
                    old_target = (
                        target
                        if old_channel_id in (None, target.id)
                        else await self._resolve_channel(interaction.guild, old_channel_id)
                    )
                    if old_target is not None:
                        await self._delete_messages(old_target, old_report_ids)
                self.db.mark_report_posted(thread.id, new_report_ids, target.id)
                log.info("Report for thread %s posted in channel %s", thread.id, target.id)
                await interaction.followup.send(
                    texts.SUMMARY_SENT_TO_CHANNEL.format(channel=target.id), ephemeral=True
                )
            else:
                try:
                    for embed in embeds:
                        await interaction.followup.send(embed=embed, ephemeral=True)
                except discord.HTTPException as error:
                    log.error("Could not send ephemeral report for thread %s: %s", thread.id, error)
                    await interaction.followup.send(texts.SUMMARY_POST_FAILED, ephemeral=True)
                    return
                if old_report_ids and old_channel_id is not None:
                    old_target = await self._resolve_channel(interaction.guild, old_channel_id)
                    if old_target is not None:
                        await self._delete_messages(old_target, old_report_ids)
                self.db.mark_report_posted(thread.id)
                log.info("Ephemeral report sent for thread %s", thread.id)
                await interaction.followup.send(texts.SUMMARY_DONE, ephemeral=True)
        finally:
            self._summarizing.discard(thread.id)

    async def _resolve_channel(
        self, guild: discord.Guild, channel_id: int
    ) -> discord.TextChannel | discord.Thread | None:
        channel = guild.get_channel_or_thread(channel_id)
        if channel is not None:
            return channel
        try:
            fetched = await self.fetch_channel(channel_id)
        except discord.HTTPException as error:
            log.warning("Could not fetch channel %s: %s", channel_id, error)
            return None
        return fetched if isinstance(fetched, (discord.TextChannel, discord.Thread)) else None

    @staticmethod
    async def _delete_messages(
        channel: discord.TextChannel | discord.Thread, message_ids: Sequence[int]
    ) -> None:
        for message_id in message_ids:
            try:
                await channel.get_partial_message(message_id).delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as error:
                log.warning(
                    "Could not delete old report message %s in channel %s: %s",
                    message_id,
                    channel.id,
                    error,
                )

    @staticmethod
    async def _thread_comments_by_author(thread: discord.Thread) -> dict[int, list[str]]:
        """What players wrote directly in the thread, grouped by author ID."""
        by_author: dict[int, list[str]] = {}
        async for message in thread.history(limit=None, oldest_first=True):
            if message.author.bot or message.id == thread.id:
                continue
            if message.type not in _COMMENT_MESSAGE_TYPES:
                continue
            if text := message.content.strip():
                by_author.setdefault(message.author.id, []).append(text)
        return by_author

    @staticmethod
    def _merge_comments(
        stored_comments: Sequence, thread_comments_by_author: dict[int, list[str]]
    ) -> list[str]:
        """Combine anonymous DB comments and thread messages per anonymous author."""
        by_author: dict[int, list[str]] = {}
        for row in stored_comments:
            by_author.setdefault(row["user_id"], []).append(row["content"])
        for author_id, parts in thread_comments_by_author.items():
            by_author.setdefault(author_id, []).extend(parts)
        return ["\n\n".join(parts) for parts in by_author.values()]

    async def build_report(
        self,
        title: str,
        submissions,
        thread_comments: Sequence[str] = (),
        comments_unreadable: bool = False,
    ) -> list[discord.Embed]:
        # Comments typed into the form of an earlier version come first.
        comments = [s["comment"] for s in submissions if s["comment"]] + list(thread_comments)
        embeds = [report.statistics_embed(title, ratings.calculate(submissions), len(comments))]
        if comments_unreadable:
            embeds.append(report.notice_embed(texts.COMMENTS_UNREADABLE))
        elif not comments:
            embeds.append(report.notice_embed(texts.NO_COMMENTS))
        if not comments:
            return embeds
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
        context = await self._mission_context(interaction)
        if context is None:
            return
        thread, settings = context
        if not self._is_manager(interaction, settings):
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

    # /aar-history

    async def show_history(self, interaction: discord.Interaction) -> None:
        settings = self.db.get_settings(interaction.guild_id)
        if settings is None:
            await self._tell(interaction, texts.NOT_SET_UP)
            return
        missions = self.db.list_recent_missions(settings["forum_channel_id"])
        entries = [
            (mission, ratings.calculate(self.db.list_submissions(mission["thread_id"])))
            for mission in missions
        ]
        await interaction.response.send_message(
            embed=report.history_embed(entries), ephemeral=True
        )

    # /aar-setup, /aar-settings, /aar-reset

    async def _require_admin(self, interaction: discord.Interaction) -> bool:
        # Discord hides these commands from others, but server settings can
        # override that, so check here as well.
        if interaction.permissions.administrator:
            return True
        await self._tell(interaction, texts.NOT_ALLOWED)
        return False

    async def configure(
        self,
        interaction: discord.Interaction,
        forum: discord.ForumChannel,
        manager: discord.Role | None = None,
        report_channel: discord.TextChannel | discord.Thread | None = None,
    ) -> None:
        if not await self._require_admin(interaction):
            return
        if manager is not None and manager.is_default():
            await self._tell(interaction, texts.EVERYONE_NOT_ALLOWED)
            return
        self.db.save_settings(
            interaction.guild_id,
            forum.id,
            manager.id if manager else None,
            report_channel.id if report_channel else None,
        )
        log.info("Server %s set up with forum %s", interaction.guild_id, forum.id)
        lines = [texts.SETUP_SAVED, self._describe_settings(interaction.guild_id)]
        lines.extend(self._setup_warnings(interaction.guild.me, forum))
        await self._tell(interaction, "\n".join(lines))

    @staticmethod
    def _setup_warnings(me: discord.Member, forum: discord.ForumChannel) -> list[str]:
        granted = forum.permissions_for(me)
        missing = [name for flag, name in REQUIRED_PERMISSIONS if not getattr(granted, flag)]
        if missing:
            return [texts.MISSING_PERMISSIONS.format(permissions=", ".join(missing))]
        return []

    def _describe_settings(self, guild_id: int) -> str:
        settings = self.db.get_settings(guild_id)
        manager = settings["manager_role_id"]
        report_channel = settings["report_channel_id"]
        return texts.SETTINGS.format(
            forum=settings["forum_channel_id"],
            manager=f"<@&{manager}>" if manager else texts.ADMINS_ONLY,
            report_channel=(
                f"<#{report_channel}>" if report_channel else texts.REPORT_EPHEMERAL_ONLY
            ),
        )

    async def show_settings(self, interaction: discord.Interaction) -> None:
        if not await self._require_admin(interaction):
            return
        if self.db.get_settings(interaction.guild_id) is None:
            await self._tell(interaction, texts.NOT_SET_UP)
            return
        await self._tell(interaction, self._describe_settings(interaction.guild_id))

    async def reset_settings(self, interaction: discord.Interaction) -> None:
        if not await self._require_admin(interaction):
            return
        if not self.db.delete_settings(interaction.guild_id):
            await self._tell(interaction, texts.NOT_SET_UP)
            return
        log.info("Server %s settings removed", interaction.guild_id)
        await self._tell(interaction, texts.SETTINGS_CLEARED)

    async def _on_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        log.error("Slash command failed", exc_info=error)
        await reply_error(interaction)
