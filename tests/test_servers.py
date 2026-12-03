"""Per-server setup, and keeping servers apart."""

import sqlite3
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from aarbot import texts
from aarbot.bot import AARBot
from aarbot.db import Database, SaveResult

from .conftest import (
    FORUM_ID,
    GUILD_ID,
    MANAGER_ROLE_ID,
    make_interaction,
    make_thread,
    ratings,
    reply,
)

OTHER_GUILD, OTHER_FORUM, OTHER_ROLE = 800, 300, 666
ALL_PERMISSIONS = discord.Permissions.all()


def make_forum(forum_id=FORUM_ID, permissions=ALL_PERMISSIONS):
    forum = MagicMock(spec=discord.ForumChannel)
    forum.id = forum_id
    forum.permissions_for.return_value = permissions
    return forum


def make_role(role_id, default=False, mentionable=True):
    role = MagicMock(spec=discord.Role)
    role.id = role_id
    role.is_default.return_value = default
    role.mentionable = mentionable
    return role


def admin(guild_id=GUILD_ID):
    return make_interaction(None, admin=True, guild_id=guild_id)


@pytest.fixture
def fresh_bot(config, db):
    return AARBot(config, db)


@pytest.mark.parametrize("method", ["open_form", "summarize_mission", "reopen_mission"])
async def test_commands_explain_that_setup_is_needed(fresh_bot, db, method):
    interaction = make_interaction(make_thread(), admin=True)
    await getattr(fresh_bot, method)(interaction)
    assert reply(interaction) == texts.NOT_SET_UP
    assert db.get_mission(1) is None


async def test_new_posts_are_ignored_until_set_up(fresh_bot, db):
    thread = make_thread()
    await fresh_bot.on_thread_create(thread)
    thread.send.assert_not_awaited()
    assert db.get_mission(1) is None


async def test_setup_saves_replaces_and_shows_settings(fresh_bot, db):
    first = admin()
    await fresh_bot.configure(first, make_forum(), make_role(1), make_role(2))
    message = reply(first)
    assert message.startswith(texts.SETUP_SAVED) and "Pozor" not in message
    assert all(part in message for part in (f"<#{FORUM_ID}>", "<@&1>", "<@&2>"))

    shown = admin()
    await fresh_bot.show_settings(shown)
    assert "<@&1>" in reply(shown)

    # Running setup again replaces everything: omitted roles are cleared.
    again = admin()
    await fresh_bot.configure(again, make_forum(OTHER_FORUM))
    assert texts.ADMINS_ONLY in reply(again)
    settings = db.get_settings(GUILD_ID)
    assert (
        settings["forum_channel_id"],
        settings["manager_role_id"],
        settings["ping_role_id"],
    ) == (OTHER_FORUM, None, None)


@pytest.mark.parametrize("method", ["configure", "show_settings", "reset_settings"])
async def test_only_admins_change_or_see_settings(bot, db, method):
    # Even the manager role is not enough.
    interaction = make_interaction(None, roles=(MANAGER_ROLE_ID,))
    arguments = (make_forum(OTHER_FORUM),) if method == "configure" else ()
    await getattr(bot, method)(interaction, *arguments)
    assert reply(interaction) == texts.NOT_ALLOWED
    assert db.get_settings(GUILD_ID)["forum_channel_id"] == FORUM_ID


@pytest.mark.parametrize("which", ["manager", "ping"])
async def test_everyone_role_is_refused(fresh_bot, db, which):
    interaction = admin()
    await fresh_bot.configure(interaction, make_forum(), **{which: make_role(1, default=True)})
    assert reply(interaction) == texts.EVERYONE_NOT_ALLOWED
    assert db.get_settings(GUILD_ID) is None


async def test_setup_warns_about_missing_permissions(fresh_bot, db):
    interaction = admin()
    forum = make_forum(permissions=discord.Permissions(view_channel=True))
    await fresh_bot.configure(interaction, forum, ping=make_role(2, mentionable=False))
    message = reply(interaction)
    assert "Embed Links" in message and "Manage Threads" in message
    assert "View Channel" not in message
    assert texts.PING_NOT_MENTIONABLE in message
    assert db.get_settings(GUILD_ID) is not None  # saved despite the warnings


async def test_reset_keeps_submissions(bot, db):
    db.ensure_mission(1, FORUM_ID, "OP")
    db.save_submission(1, 10, "A", ratings())
    first, second = admin(), admin()
    await bot.reset_settings(first)
    await bot.reset_settings(second)
    assert (reply(first), reply(second)) == (texts.SETTINGS_CLEARED, texts.NOT_SET_UP)
    assert len(db.list_submissions(1)) == 1


async def test_servers_do_not_share_forums_or_roles(bot, db):
    db.save_settings(OTHER_GUILD, OTHER_FORUM, OTHER_ROLE, ping_role_id=9)
    theirs = make_thread(2, parent_id=OTHER_FORUM, guild_id=OTHER_GUILD)
    await bot.on_thread_create(theirs)
    assert theirs.send.await_args.args[0].startswith("<@&9>")
    ours = make_thread(1)
    await bot.on_thread_create(ours)
    assert "<@&" not in ours.send.await_args.args[0]

    # The other server's forum is not valid here.
    wrong = make_interaction(make_thread(3, parent_id=OTHER_FORUM))
    await bot.open_form(wrong)
    assert reply(wrong) == texts.WRONG_PLACE

    # A manager role only counts on its own server.
    foreign = make_interaction(theirs, roles=(MANAGER_ROLE_ID,), guild_id=OTHER_GUILD)
    await bot.summarize_mission(foreign)
    assert reply(foreign) == texts.NOT_ALLOWED
    own = make_interaction(theirs, roles=(OTHER_ROLE,), guild_id=OTHER_GUILD)
    await bot.summarize_mission(own)
    assert reply(own) == texts.NO_SUBMISSIONS


# The schema of the first release, before server settings moved into the database.
OLD_SCHEMA = """
CREATE TABLE missions (
    thread_id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL, title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at TEXT NOT NULL, closed_at TEXT, report_posted_at TEXT, prompt_posted_at TEXT
);
CREATE TABLE submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id INTEGER NOT NULL REFERENCES missions (thread_id),
    user_id INTEGER NOT NULL, user_name TEXT NOT NULL,
    design INTEGER NOT NULL, enemies INTEGER NOT NULL, tempo INTEGER NOT NULL,
    performance INTEGER NOT NULL, comment TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL, UNIQUE (thread_id, user_id)
);
INSERT INTO missions (thread_id, channel_id, title, created_at) VALUES (1, 100, 'Old', 'then');
INSERT INTO submissions
    (thread_id, user_id, user_name, design, enemies, tempo, performance, comment, submitted_at)
    VALUES (1, 10, 'A', 8, 7, 9, 5, 'old comment', 'then');
"""


def test_database_from_the_first_release_is_upgraded(tmp_path):
    path = str(tmp_path / "old.sqlite3")
    old = sqlite3.connect(path)
    old.executescript(OLD_SCHEMA)
    old.close()

    upgraded = Database(path)
    row = upgraded.get_submission(1, 10)
    assert (row["message_id"], row["published"]) == (None, 0)
    upgraded.mark_published(1, 10, 42)
    upgraded.close()

    upgraded = Database(path)  # upgrading twice is harmless
    assert upgraded.get_submission(1, 10)["message_id"] == 42
    assert upgraded.get_settings(GUILD_ID) is None
    upgraded.save_settings(GUILD_ID, FORUM_ID)
    assert upgraded.get_mission(1)["title"] == "Old"
    # The old comment column stays but is unused: saving still works without it.
    assert upgraded.save_submission(1, 10, "A", ratings(design=2)) is SaveResult.UPDATED
    assert upgraded.get_submission(1, 10)["design"] == 2
    upgraded.close()
