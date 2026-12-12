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
from .ui import RateView, RatingModal, reply_error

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
    ("manage_threads", "Manage Threads"),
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
            forum=texts.OPTION_FORUM, manager=texts.OPTION_MANAGER, ping=texts.OPTION_PING
        )
        @app_commands.default_permissions(administrator=True)
        async def run(
            interaction: discord.Interaction,
            forum: discord.ForumChannel,
            manager: discord.Role | None = None,
            ping: discord.Role | None = None,
        ) -> None:
            await self.configure(interaction, forum, manager, ping)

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

    @staticmethod
    async def _edit_thread(thread: discord.Thread, **changes: bool) -> bool:
        """Lock or close a post. Needs the Manage Threads permission."""
        try:
            await thread.edit(**changes, reason="AAR")
        except discord.HTTPException as error:
            log.error("Could not change thread %s to %s: %s", thread.id, changes, error)
            return False
        return True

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
        await self.post_prompt(thread, settings["ping_role_id"])

    @staticmethod
    def _prompt_content(ping_role_id: int | None, rating_count: int = 0) -> str:
        content = texts.PROMPT
        if ping_role_id is not None:
            content = f"<@&{ping_role_id}>\n{content}"
        if rating_count > 0:
            content = f"{content}\n\n{texts.PROMPT_RATING_COUNT.format(count=rating_count)}"
        return content

    async def post_prompt(
        self, thread: discord.Thread, ping_role_id: int | None = None, sleep=asyncio.sleep
    ) -> None:
        content = self._prompt_content(ping_role_id)
        mentions = discord.AllowedMentions.none()
        if ping_role_id is not None:
            mentions.roles = [discord.Object(id=ping_role_id)]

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
            settings = self.db.get_settings(thread.guild.id)
            ping_role_id = settings["ping_role_id"] if settings is not None else None
            content = self._prompt_content(ping_role_id, self.db.count_submissions(thread.id))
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
            embed = report.submission_embed(submission, user.display_avatar.url)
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
            thread_comments: list[str] = []
            unreadable = False
            try:
                thread_comments = await self._thread_comments(thread)
            except discord.HTTPException as error:
                log.error("Could not read the comments in thread %s: %s", thread.id, error)
                unreadable = True
            embeds = await self.build_report(
                thread.name, submissions, thread_comments, comments_unreadable=unreadable
            )
            old_report_ids = self.db.get_report_message_ids(thread.id)
            new_report_ids: list[int] = []
            try:
                for embed in embeds:
                    new_report_ids.append((await thread.send(embed=embed)).id)
            except discord.HTTPException as error:
                log.error("Could not post the report in thread %s: %s", thread.id, error)
                await interaction.followup.send(texts.SUMMARY_POST_FAILED, ephemeral=True)
                return
            await self._delete_messages(thread, old_report_ids)
            self.db.mark_report_posted(thread.id, new_report_ids)
            log.info("Report posted in thread %s", thread.id)
            locked = await self._edit_thread(thread, locked=True)
            result = texts.SUMMARY_DONE if locked else texts.SUMMARY_NOT_LOCKED
            try:
                await interaction.followup.send(result, ephemeral=True)
            finally:
                # Closed last: replying inside an already closed post can fail.
                if locked:
                    await self._edit_thread(thread, archived=True)
        finally:
            self._summarizing.discard(thread.id)

    @staticmethod
    async def _delete_messages(thread: discord.Thread, message_ids: Sequence[int]) -> None:
        for message_id in message_ids:
            try:
                await thread.get_partial_message(message_id).delete()
            except discord.NotFound:
                pass
            except discord.HTTPException as error:
                log.warning(
                    "Could not delete old report message %s in thread %s: %s",
                    message_id,
                    thread.id,
                    error,
                )

    @staticmethod
    async def _thread_comments(thread: discord.Thread) -> list[str]:
        """What players wrote in the thread, grouped per anonymous author.

        The first post is the mission author's description, and bots (including
        this one, which posts the ratings) are not players giving feedback.
        Grouping messages by author keeps one player writing several messages
        from being counted as multiple players in the AI analysis.
        """
        by_author: dict[int, list[str]] = {}
        async for message in thread.history(limit=None, oldest_first=True):
            if message.author.bot or message.id == thread.id:
                continue
            if message.type not in _COMMENT_MESSAGE_TYPES:
                continue
            if text := message.content.strip():
                by_author.setdefault(message.author.id, []).append(text)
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
        unlocked = await self._edit_thread(thread, locked=False, archived=False)
        await self._tell(interaction, texts.REOPENED if unlocked else texts.REOPENED_STILL_LOCKED)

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
        ping: discord.Role | None = None,
    ) -> None:
        if not await self._require_admin(interaction):
            return
        if any(role is not None and role.is_default() for role in (manager, ping)):
            await self._tell(interaction, texts.EVERYONE_NOT_ALLOWED)
            return
        self.db.save_settings(
            interaction.guild_id,
            forum.id,
            manager.id if manager else None,
            ping.id if ping else None,
        )
        log.info("Server %s set up with forum %s", interaction.guild_id, forum.id)
        lines = [texts.SETUP_SAVED, self._describe_settings(interaction.guild_id)]
        lines.extend(self._setup_warnings(interaction.guild.me, forum, ping))
        await self._tell(interaction, "\n".join(lines))

    @staticmethod
    def _setup_warnings(
        me: discord.Member, forum: discord.ForumChannel, ping: discord.Role | None
    ) -> list[str]:
        granted = forum.permissions_for(me)
        missing = [name for flag, name in REQUIRED_PERMISSIONS if not getattr(granted, flag)]
        warnings = []
        if missing:
            warnings.append(texts.MISSING_PERMISSIONS.format(permissions=", ".join(missing)))
        if ping is not None and not (ping.mentionable or granted.mention_everyone):
            warnings.append(texts.PING_NOT_MENTIONABLE)
        return warnings

    def _describe_settings(self, guild_id: int) -> str:
        settings = self.db.get_settings(guild_id)
        manager, ping = settings["manager_role_id"], settings["ping_role_id"]
        return texts.SETTINGS.format(
            forum=settings["forum_channel_id"],
            manager=f"<@&{manager}>" if manager else texts.ADMINS_ONLY,
            ping=f"<@&{ping}>" if ping else texts.NO_ROLE,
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
