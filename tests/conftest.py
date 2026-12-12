from itertools import count
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from aarbot.bot import AARBot
from aarbot.config import Config
from aarbot.db import Database

GUILD_ID = 700
FORUM_ID = 100
MANAGER_ROLE_ID = 555


def ratings(design=8, enemies=7, tempo=9, performance=5, platoon_leader=8):
    return {
        "design": design,
        "enemies": enemies,
        "tempo": tempo,
        "platoon_leader": platoon_leader,
        "performance": performance,
    }


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "test.sqlite3"))
    yield database
    database.close()


@pytest.fixture
def config():
    return Config(
        discord_token="test-token",
        openrouter_api_key="test-key",
        openrouter_model="test/model",
        openrouter_base_url="http://127.0.0.1:9",  # nothing listens here
    )


@pytest.fixture
def bot(config, db):
    """A bot already set up on one server."""
    db.save_settings(GUILD_ID, FORUM_ID, manager_role_id=MANAGER_ROLE_ID)
    return AARBot(config, db)


def make_thread(thread_id=1, parent_id=FORUM_ID, name="OP Test", guild_id=GUILD_ID):
    thread = MagicMock(spec=discord.Thread)
    thread.id = thread_id
    thread.guild = MagicMock(spec=discord.Guild)
    thread.guild.id = guild_id
    thread.parent_id = parent_id
    thread.name = name
    message_ids = count(thread_id * 1000)
    thread.send = AsyncMock(side_effect=lambda *a, **k: MagicMock(id=next(message_ids)))
    posts = {}  # message id -> partial message, to inspect edits and deletes
    thread.get_partial_message = MagicMock(
        side_effect=lambda i: posts.setdefault(i, MagicMock(edit=AsyncMock(), delete=AsyncMock()))
    )
    thread.posts = posts
    thread.edit = AsyncMock()

    # What people wrote in the thread. The first post of a forum thread has the
    # thread's own ID. Everything written through say() comes after it.
    thread.messages = [make_message(thread_id, "Popis mise od autora")]
    thread.next_message_id = count(thread_id * 1000 + 500)

    async def history(**kwargs):
        for message in list(thread.messages):
            yield message

    thread.history = MagicMock(side_effect=history)
    return thread


def make_message(
    message_id, content, *, bot=False, kind=discord.MessageType.default, author_id=None
):
    message = MagicMock(spec=discord.Message)
    message.id = message_id
    message.content = content
    message.type = kind
    message.author = MagicMock(spec=discord.Member)
    message.author.id = message_id if author_id is None else author_id
    message.author.bot = bot
    return message


def say(thread, content, **kwargs):
    """A player writes a message in the thread."""
    thread.messages.append(make_message(next(thread.next_message_id), content, **kwargs))


def make_interaction(
    channel, user_id=10, name="Player", admin=False, roles=(), guild_id=GUILD_ID
):
    interaction = MagicMock(spec=discord.Interaction)
    interaction.channel = channel
    interaction.guild_id = guild_id
    interaction.guild = MagicMock(spec=discord.Guild)
    interaction.guild.id = guild_id
    interaction.guild.me = MagicMock(spec=discord.Member)
    interaction.permissions = discord.Permissions(administrator=admin)
    user = MagicMock(spec=discord.Member)
    user.id = user_id
    user.display_name = name
    user.display_avatar.url = "https://cdn.example.test/avatar.png"
    user.get_role.side_effect = lambda role_id: object() if role_id in roles else None
    interaction.user = user
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.response.is_done.return_value = False
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


def reply(interaction):
    """The text of the private reply sent to the user."""
    call = interaction.response.send_message.await_args or interaction.followup.send.await_args
    assert call.kwargs["ephemeral"] is True
    return call.args[0]


def add_legacy_comment(db, thread_id, user_id, comment, published=True):
    """A comment typed into the form of an earlier version. Only the database has it."""
    with db._conn:
        db._conn.execute(
            "UPDATE submissions SET comment = ?, published = ? WHERE thread_id = ? AND user_id = ?",
            (comment, int(published), thread_id, user_id),
        )
