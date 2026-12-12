"""Command and form behaviour, with Discord objects replaced by mocks."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from aarbot import openrouter, texts
from aarbot.ui import RateView, RatingModal

from .conftest import (
    FORUM_ID,
    GUILD_ID,
    MANAGER_ROLE_ID,
    make_interaction,
    add_legacy_comment,
    make_thread,
    ratings,
    reply,
    say,
)

ANALYSIS = openrouter.Analysis(["dobré"], ["horší"], ["téma"], ["rada"], "celkem fajn")


@pytest.fixture(autouse=True)
def no_real_waiting(monkeypatch):
    async def summarize(comments, **kwargs):
        return openrouter.Analysis(["dobré"], ["horší"], ["téma"], ["rada"], "celkem fajn")

    monkeypatch.setattr(openrouter, "summarize", summarize)


def fill(modal, **values):
    """Set the form values the way Discord does on submit."""
    for key, value in ratings(**values).items():
        modal.ratings[key]._values = [str(value)]


async def open_form(bot, thread, **who):
    interaction = make_interaction(thread, **who)
    await bot.open_form(interaction)
    return interaction


async def submit(bot, thread, user_id=10, **values):
    opened = await open_form(bot, thread, user_id=user_id)
    modal = opened.response.send_modal.await_args.args[0]
    fill(modal, **values)
    interaction = make_interaction(thread, user_id=user_id)
    await modal.on_submit(interaction)
    return interaction


async def summarize(bot, thread, **who):
    interaction = make_interaction(thread, **({"admin": True} | who))
    await bot.summarize_mission(interaction)
    return interaction


def sent_embeds(thread):
    return [c.kwargs["embed"].to_dict() for c in thread.send.await_args_list if "embed" in c.kwargs]


def sent_text(thread):
    return str(sent_embeds(thread))


def ephemeral_embeds(interaction):
    embeds = []
    for call in interaction.followup.send.await_args_list:
        assert call.kwargs["ephemeral"] is True
        if "embed" in call.kwargs:
            embeds.append(call.kwargs["embed"].to_dict())
    return embeds


def ephemeral_text(interaction):
    return str(ephemeral_embeds(interaction))


def http_error(kind, status):
    return kind(MagicMock(status=status, reason="error"), "failed")


async def test_form_fits_discord_limits(bot):
    payload = RatingModal(bot, 1).to_dict()
    assert len(payload["components"]) == 5  # one rating per category, all 5 modal slots used
    assert len(payload["title"]) <= 45
    for label in payload["components"]:
        assert len(label["label"]) <= 45 and len(label["description"]) <= 100
    assert len(payload["components"][0]["component"]["options"]) == 10


async def test_button_is_persistent(bot):
    assert RateView(bot).is_persistent()
    assert len(texts.PROMPT) < 1900


def test_commands_and_intents(bot):
    payloads = {c.name: c.to_dict(bot.tree) for c in bot.tree.get_commands()}
    assert sorted(payloads) == [
        "aar",
        "aar-comment",
        "aar-history",
        "aar-reopen",
        "aar-reset",
        "aar-settings",
        "aar-setup",
        "aar-summary",
    ]
    admin_only = str(discord.Permissions(administrator=True).value)
    for name, payload in payloads.items():
        assert len(payload["description"]) <= 100
        assert payload["contexts"] == [0] and payload["integration_types"] == [0]
        hidden = name in ("aar-setup", "aar-settings", "aar-reset")
        assert str(payload["default_member_permissions"]) == (admin_only if hidden else "None")
    options = payloads["aar-setup"]["options"]
    assert [(o["name"], o["required"]) for o in options] == [
        ("forum", True),
        ("manager", False),
        ("report_channel", False),
    ]
    # discord.py counts media channels, which also consist of posts, as forums.
    assert options[0]["channel_types"] == [
        discord.ChannelType.forum.value,
        discord.ChannelType.media.value,
    ]
    assert all(len(o["description"]) <= 100 for o in options)
    # Message Content is needed to read the players' comments in the thread.
    assert bot.intents.message_content
    assert not (bot.intents.members or bot.intents.presences)


@pytest.mark.parametrize("method", ["open_form", "summarize_mission", "reopen_mission"])
@pytest.mark.parametrize(
    "channel", [make_thread(parent_id=999), MagicMock(spec=discord.TextChannel)]
)
async def test_commands_only_work_in_the_configured_forum(bot, db, method, channel):
    interaction = make_interaction(channel, admin=True)
    await getattr(bot, method)(interaction)
    assert reply(interaction) == texts.WRONG_PLACE
    assert db.get_mission(1) is None


async def test_submission_is_posted_in_the_thread(bot, db):
    thread = make_thread()
    assert reply(await submit(bot, thread, design=4)) == texts.SAVED
    [post] = sent_embeds(thread)
    assert post["author"]["name"] == texts.ANONYMOUS_RATING
    assert "icon_url" not in post["author"]
    assert "Player" not in str(post)
    assert "description" not in post  # comments are submitted separately
    assert [(f["name"], f["value"]) for f in post["fields"]] == [
        ("Design mise", "**4/10**"),
        ("Nepřátelé", "**7/10**"),
        ("Tempo", "**9/10**"),
        ("Velitel čety", "**8/10**"),
        ("Výkon", "**5/10**"),
    ]
    row = db.get_submission(1, 10)
    assert row["user_name"] == "Player"
    assert (row["message_id"], row["published"]) == (1000, 1)


async def test_resubmitting_edits_the_same_post(bot, db):
    thread = make_thread()
    await submit(bot, thread, design=4)

    opened = await open_form(bot, thread)
    modal = opened.response.send_modal.await_args.args[0]
    assert [o.value for o in modal.ratings["design"].options if o.default] == ["4"]

    assert reply(await submit(bot, thread, design=9)) == texts.UPDATED
    assert thread.send.await_count == 1
    edited = thread.posts[1000].edit.await_args.kwargs["embed"].to_dict()
    assert edited["fields"][0]["value"] == "**9/10**"
    assert [r["design"] for r in db.list_submissions(1)] == [9]


async def test_each_player_gets_their_own_post(bot, db):
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    await submit(bot, thread, user_id=11)
    assert [r["message_id"] for r in db.list_submissions(1)] == [1000, 1001]


async def test_quick_double_submit_posts_once(bot):
    thread = make_thread()
    send = thread.send.side_effect

    async def slow_send(*args, **kwargs):
        await asyncio.sleep(0.01)
        return send(*args, **kwargs)

    thread.send.side_effect = slow_send
    await asyncio.gather(submit(bot, thread, design=3), submit(bot, thread, design=8))
    assert thread.send.await_count == 1
    thread.posts[1000].edit.assert_awaited_once()


async def test_deleted_post_is_sent_again(bot, db):
    thread = make_thread()
    await submit(bot, thread)
    thread.get_partial_message(1000).edit.side_effect = http_error(discord.NotFound, 404)
    assert reply(await submit(bot, thread)) == texts.UPDATED
    assert db.get_submission(1, 10)["message_id"] == 1001


@pytest.mark.parametrize("already_posted", [False, True])
async def test_failed_post_is_saved_and_can_be_sent_again(bot, db, already_posted):
    thread = make_thread()
    send = thread.send.side_effect
    if already_posted:
        await submit(bot, thread, design=4)
        thread.get_partial_message(1000).edit.side_effect = http_error(discord.Forbidden, 403)
    else:
        thread.send.side_effect = http_error(discord.Forbidden, 403)
    late = await submit(bot, thread, design=9)
    assert reply(late) == texts.SAVED_NOT_POSTED
    row = db.get_submission(1, 10)
    assert (row["design"], row["published"]) == (9, 0)

    thread.get_partial_message(1000).edit.side_effect = None
    thread.send.side_effect = send
    assert reply(await submit(bot, thread, design=9)) in (texts.SAVED, texts.UPDATED)
    assert db.get_submission(1, 10)["published"] == 1


async def test_submission_parsed_from_a_discord_payload(bot, db):
    """Run the library's own parsing of what Discord sends on submit."""
    thread = make_thread()
    modal = (await open_form(bot, thread)).response.send_modal.await_args.args[0]
    components = [
        {"type": 18, "component": {"type": 3, "custom_id": s.custom_id, "values": [str(v)]}}
        for s, v in zip(modal.ratings.values(), (2, 3, 4, 6, 5))
    ]
    interaction = make_interaction(thread)
    await modal._scheduled_task(interaction, components, {})
    assert reply(interaction) == texts.SAVED
    row = db.get_submission(1, 10)
    assert [row[k] for k in ratings()] == [2, 3, 4, 6, 5] and row["comment"] == ""


@pytest.mark.parametrize(
    "name, expected",
    [
        ("aar", None),
        ("aar-summary", texts.NO_SUBMISSIONS),
        ("aar-reopen", texts.NOT_CLOSED),
        ("aar-reset", texts.SETTINGS_CLEARED),
    ],
)
async def test_slash_commands_reach_their_handlers(bot, name, expected):
    interaction = make_interaction(make_thread(), admin=True)
    await bot.tree.get_command(name)._do_call(interaction, {})
    if expected is None:
        interaction.response.send_modal.assert_awaited_once()
    else:
        assert reply(interaction) == expected


async def test_startup_registers_global_commands(bot, monkeypatch):
    sync = AsyncMock(return_value=[1] * 6)
    monkeypatch.setattr(bot.tree, "sync", sync)
    await bot.setup_hook()
    sync.assert_awaited_once_with()  # no guild argument: global
    assert len(bot.persistent_views) == 1


async def test_old_server_only_commands_are_removed(bot, monkeypatch):
    old, clean, broken = (discord.Object(id=i) for i in (1, 2, 3))

    async def fetch(guild):
        if guild is broken:
            raise discord.Forbidden(MagicMock(status=403, reason="Forbidden"), "no access")
        return ["old command"] if guild is old else []

    sync = AsyncMock()
    monkeypatch.setattr(type(bot), "guilds", [broken, old, clean])
    monkeypatch.setattr(bot.tree, "fetch_commands", fetch)
    monkeypatch.setattr(bot.tree, "sync", sync)
    await bot.remove_server_commands()
    sync.assert_awaited_once_with(guild=old)
    assert bot.tree.get_commands(guild=old) == []


async def test_form_opened_before_closing_cannot_be_submitted(bot, db):
    thread = make_thread()
    opened = await open_form(bot, thread)
    modal = opened.response.send_modal.await_args.args[0]
    db.close_mission(thread.id)
    fill(modal)
    late = make_interaction(thread)
    await modal.on_submit(late)
    assert reply(late) == texts.CLOSED
    assert db.list_submissions(thread.id) == []


@pytest.mark.parametrize("method", ["summarize_mission", "reopen_mission"])
async def test_ordinary_members_cannot_manage(bot, db, method):
    thread = make_thread()
    await submit(bot, thread)
    interaction = make_interaction(thread, roles=(123,))
    await getattr(bot, method)(interaction)
    assert reply(interaction) == texts.NOT_ALLOWED
    assert db.get_mission(1)["status"] == "open"


async def test_manager_role_can_summarize(bot, db):
    thread = make_thread()
    await submit(bot, thread)
    done = await summarize(bot, thread, admin=False, roles=(MANAGER_ROLE_ID,))
    assert reply(done) == texts.SUMMARY_DONE


async def test_no_submissions_leaves_mission_open(bot, db):
    thread = make_thread()
    assert reply(await summarize(bot, thread)) == texts.NO_SUBMISSIONS
    assert db.get_mission(1)["status"] == "open"
    thread.send.assert_not_awaited()


async def test_summary_then_reopen_cycle(bot, db):
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    await submit(bot, thread, user_id=11)
    say(thread, "První")
    say(thread, "Druhý")

    done = await summarize(bot, thread)
    assert reply(done) == texts.SUMMARY_DONE
    # Only the two anonymous player ratings were posted publicly in the thread.
    assert thread.send.await_count == 2
    thread.edit.assert_not_awaited()
    summary = ephemeral_text(done)
    assert "Počet hodnocení: 2" in summary and "celkem fajn" in summary
    assert "První" not in summary and texts.COMMENTS_TITLE not in summary
    assert reply(await open_form(bot, thread, user_id=12)) == texts.CLOSED
    assert reply(await summarize(bot, thread)) == texts.ALREADY_SUMMARIZED

    reopened = make_interaction(thread, admin=True)
    await bot.reopen_mission(reopened)
    assert reply(reopened) == texts.REOPENED
    thread.edit.assert_not_awaited()
    await submit(bot, thread, user_id=12)
    assert len(db.list_submissions(1)) == 3
    assert reply(await summarize(bot, thread)) == texts.SUMMARY_DONE


async def test_summary_does_not_lock_or_archive_the_post(bot):
    thread = make_thread()
    await submit(bot, thread)
    await summarize(bot, thread)
    thread.edit.assert_not_awaited()

    reopened = make_interaction(thread, admin=True)
    await bot.reopen_mission(reopened)
    assert reply(reopened) == texts.REOPENED
    thread.edit.assert_not_awaited()
    thread.send.side_effect = http_error(discord.Forbidden, 403)
    await summarize(bot, thread)
    thread.edit.assert_not_awaited()


async def test_ai_gets_the_human_comments_written_in_the_thread(bot, monkeypatch):
    seen = {}

    async def spy(comments, **kwargs):
        seen["comments"] = comments
        return ANALYSIS

    monkeypatch.setattr(openrouter, "summarize", spy)
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "Mise byla skvělá")
    say(thread, "Tempo bylo pomalé")
    say(thread, "Rating embed from the bot", bot=True)
    say(thread, "")  # only an attachment
    say(thread, "   ")
    say(thread, "pinned a message", kind=discord.MessageType.pins_add)
    say(thread, "Druhý komentář od téhož hráče")
    await summarize(bot, thread)
    assert seen["comments"] == [
        "Mise byla skvělá",
        "Tempo bylo pomalé",
        "Druhý komentář od téhož hráče",
    ]  # the mission author's first post is not feedback


async def test_report_shows_how_many_comments_were_written(bot, db):
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    await submit(bot, thread, user_id=11)
    add_legacy_comment(db, 1, 11, "Z dřívějšího formuláře")
    say(thread, "První")
    say(thread, "Druhý")
    done = await summarize(bot, thread)
    assert "Počet komentářů: 3" in ephemeral_text(done)


async def test_comments_from_the_old_form_are_still_used(bot, db, monkeypatch):
    seen = {}

    async def spy(comments, **kwargs):
        seen["comments"] = comments
        return ANALYSIS

    monkeypatch.setattr(openrouter, "summarize", spy)
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    await submit(bot, thread, user_id=11)
    add_legacy_comment(db, 1, 10, "už zveřejněný", published=True)
    add_legacy_comment(db, 1, 11, "nezveřejněný", published=False)
    say(thread, "z vlákna")
    done = await summarize(bot, thread)
    assert seen["comments"] == ["už zveřejněný", "nezveřejněný", "z vlákna"]
    # Only the one players cannot already read in a post is listed again.
    listing = [e for e in ephemeral_embeds(done) if e.get("title") == texts.COMMENTS_TITLE]
    assert "nezveřejněný" in str(listing) and "už zveřejněný" not in str(listing)
    assert "z vlákna" not in ephemeral_text(done)  # thread comments are not repeated


async def test_numbers_are_published_when_the_thread_cannot_be_read(bot, db, monkeypatch):
    call = AsyncMock()
    monkeypatch.setattr(openrouter, "summarize", call)
    thread = make_thread()
    await submit(bot, thread)

    async def unreadable(**kwargs):
        raise http_error(discord.Forbidden, 403)
        yield  # makes this an async generator, like thread.history()

    thread.history.side_effect = unreadable
    done = await summarize(bot, thread)
    assert reply(done) == texts.SUMMARY_DONE
    text = ephemeral_text(done)
    assert texts.COMMENTS_UNREADABLE in text and "8,0/10" in text
    call.assert_not_awaited()
    assert db.get_mission(1)["report_posted_at"]


async def test_summary_only_includes_its_own_mission(bot, monkeypatch):
    one, two = make_thread(1, name="OP One"), make_thread(2, name="OP Two")
    seen = []

    async def spy(comments, **kwargs):
        seen.append(comments)
        return ANALYSIS

    monkeypatch.setattr(openrouter, "summarize", spy)
    await submit(bot, one)
    await submit(bot, two)
    say(one, "jen-jedna")
    say(two, "jen-dva")
    await summarize(bot, one)
    assert seen == [["jen-jedna"]]
    assert two.send.await_count == 1  # only the player's own post, no summary


async def test_mission_is_closed_before_ai_runs(bot, db, monkeypatch):
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "Super")
    seen = {}

    async def spy(comments, **kwargs):
        seen["status"] = db.get_mission(1)["status"]
        seen["late"] = reply(await open_form(bot, thread, user_id=77))
        seen["second"] = reply(await summarize(bot, thread))
        reopen = make_interaction(thread, admin=True)
        await bot.reopen_mission(reopen)
        seen["reopen"] = reply(reopen)
        seen["comments"] = comments
        return ANALYSIS

    monkeypatch.setattr(openrouter, "summarize", spy)
    await summarize(bot, thread)
    assert seen == {
        "status": "closed",
        "late": texts.CLOSED,
        "second": texts.SUMMARY_RUNNING,
        "reopen": texts.SUMMARY_RUNNING,
        "comments": ["Super"],  # comment text only, no names or IDs
    }


@pytest.mark.parametrize("error", [openrouter.SummaryError("down"), KeyError("bug")])
async def test_numbers_are_published_when_ai_fails(bot, db, monkeypatch, error):
    monkeypatch.setattr(openrouter, "summarize", AsyncMock(side_effect=error))
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "Můj komentář")
    done = await summarize(bot, thread)
    assert reply(done) == texts.SUMMARY_DONE
    text = ephemeral_text(done)
    assert texts.AI_FAILED in text and "8,0/10" in text
    assert db.get_mission(1)["report_posted_at"]


async def test_unconfigured_ai_is_not_called(bot, monkeypatch):
    bot.config = replace(bot.config, openrouter_api_key="")
    call = AsyncMock()
    monkeypatch.setattr(openrouter, "summarize", call)
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "Komentář")
    done = await summarize(bot, thread)
    call.assert_not_awaited()
    assert texts.AI_FAILED in ephemeral_text(done)


async def test_no_comments_skips_ai(bot, monkeypatch):
    call = AsyncMock()
    monkeypatch.setattr(openrouter, "summarize", call)
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "   ")
    done = await summarize(bot, thread)
    call.assert_not_awaited()
    assert texts.NO_COMMENTS in ephemeral_text(done)


async def test_single_comment_has_no_themes(bot):
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "Jediný komentář")
    done = await summarize(bot, thread)
    assert texts.NO_THEMES in ephemeral_text(done)


async def test_failed_post_can_be_retried(bot, db):
    report_thread = make_thread(thread_id=900, parent_id=800, name="Admin AAR")
    db.save_settings(GUILD_ID, FORUM_ID, manager_role_id=MANAGER_ROLE_ID, report_channel_id=900)
    thread = make_thread()
    await submit(bot, thread)
    send = report_thread.send.side_effect
    report_thread.send.side_effect = http_error(discord.Forbidden, 403)
    interaction = make_interaction(thread, admin=True)
    interaction.guild.get_channel_or_thread.return_value = report_thread
    await bot.summarize_mission(interaction)
    assert reply(interaction) == texts.SUMMARY_POST_FAILED
    mission = db.get_mission(1)
    assert mission["status"] == "closed" and mission["report_posted_at"] is None

    report_thread.send.side_effect = send
    retry = make_interaction(thread, admin=True)
    retry.guild.get_channel_or_thread.return_value = report_thread
    await bot.summarize_mission(retry)
    assert reply(retry) == texts.SUMMARY_SENT_TO_CHANNEL.format(channel=900)


async def test_new_thread_gets_one_button_without_pings(bot, db):
    thread = make_thread()
    await bot.on_thread_create(thread)
    await bot.on_thread_create(thread)
    thread.send.assert_awaited_once()
    call = thread.send.await_args
    assert call.args[0] == texts.PROMPT
    assert call.kwargs["allowed_mentions"].to_dict() == discord.AllowedMentions.none().to_dict()


async def test_other_forums_are_ignored(bot, db):
    thread = make_thread(parent_id=999)
    await bot.on_thread_create(thread)
    thread.send.assert_not_awaited()
    assert db.get_mission(1) is None


async def test_prompt_waits_for_the_starter_message(bot, db):
    thread = make_thread()
    db.ensure_mission(1, thread.parent_id, thread.name)
    not_ready = discord.Forbidden(
        MagicMock(status=403, reason="Forbidden"), {"code": 40058, "message": "wait"}
    )
    thread.send.side_effect = [not_ready, not_ready, None]
    sleep = AsyncMock()
    await bot.post_prompt(thread, sleep=sleep)
    assert thread.send.await_count == 3 and sleep.await_count == 2
    assert db.get_mission(1)["prompt_posted_at"]


async def test_thread_comments_are_grouped_by_anonymous_author(bot, monkeypatch):
    seen = {}

    async def spy(comments, **kwargs):
        seen["comments"] = list(comments)
        return ANALYSIS

    monkeypatch.setattr(openrouter, "summarize", spy)
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "První zpráva", author_id=10)
    say(thread, "Druhá zpráva od jiného hráče", author_id=20)
    say(thread, "Dodatek od prvního", author_id=10)
    await summarize(bot, thread)
    assert seen["comments"] == [
        "První zpráva\n\nDodatek od prvního",
        "Druhá zpráva od jiného hráče",
    ]


async def test_single_author_multiple_messages_has_no_themes(bot):
    thread = make_thread()
    await submit(bot, thread)
    say(thread, "První zpráva", author_id=10)
    say(thread, "Druhá zpráva", author_id=10)
    done = await summarize(bot, thread)
    assert texts.NO_THEMES in ephemeral_text(done)


async def test_setup_hook_continues_when_command_sync_fails(bot, monkeypatch):
    monkeypatch.setattr(bot, "add_view", MagicMock())
    monkeypatch.setattr(bot.tree, "sync", AsyncMock(side_effect=http_error(discord.HTTPException, 503)))
    await bot.setup_hook()
    bot.add_view.assert_called_once()


async def test_publish_locks_are_cleaned_up_after_use(bot):
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    assert bot._publishing == {}


async def test_aar_history_lists_recent_missions(bot, db):
    one = make_thread(thread_id=10, name="OP První")
    two = make_thread(thread_id=20, name="OP Druhá")
    await submit(bot, one, user_id=1, design=6, enemies=6, tempo=6, platoon_leader=6, performance=4)
    await summarize(bot, one)
    await submit(bot, two, user_id=2, design=9, enemies=9, tempo=9, platoon_leader=9, performance=8)

    interaction = make_interaction(MagicMock(spec=discord.TextChannel))
    await bot.show_history(interaction)
    call = interaction.response.send_message.await_args
    assert call.kwargs["ephemeral"] is True
    embed = call.kwargs["embed"]
    assert embed.title == texts.HISTORY_TITLE
    assert "OP Druhá" in embed.description and "9,0/10" in embed.description
    assert texts.HISTORY_OPEN in embed.description
    assert "OP První" in embed.description and "6,0/10" in embed.description
    assert embed.description.index("OP Druhá") < embed.description.index("OP První")


async def test_aar_history_handles_empty_and_unconfigured_server(bot, db):
    interaction = make_interaction(MagicMock(spec=discord.TextChannel))
    await bot.show_history(interaction)
    embed = interaction.response.send_message.await_args.kwargs["embed"]
    assert embed.description == texts.NO_HISTORY

    unconfigured = make_interaction(MagicMock(spec=discord.TextChannel), guild_id=9999)
    await bot.show_history(unconfigured)
    assert reply(unconfigured) == texts.NOT_SET_UP


async def test_prompt_counter_counts_unique_raters_only(bot, db):
    thread = make_thread()
    await bot.on_thread_create(thread)
    prompt_id = db.get_mission(1)["prompt_message_id"]
    assert prompt_id is not None

    # First player submits: counter appears without mentioning anyone.
    await submit(bot, thread, user_id=10)
    prompt = thread.posts[prompt_id]
    assert prompt.edit.await_count == 1
    edit_call = prompt.edit.await_args
    assert "Počet hodnocení: **1**" in edit_call.kwargs["content"]
    assert edit_call.kwargs["allowed_mentions"].to_dict() == discord.AllowedMentions.none().to_dict()

    # Same player updates their rating and posts comments: counter must not increase or re-edit.
    await submit(bot, thread, user_id=10, design=10)
    say(thread, "Super mise", author_id=10)
    say(thread, "Ještě jeden komentář", author_id=10)
    assert prompt.edit.await_count == 1

    # Second distinct player submits: counter increments to 2.
    await submit(bot, thread, user_id=20)
    assert prompt.edit.await_count == 2
    assert "Počet hodnocení: **2**" in prompt.edit.await_args.kwargs["content"]
    assert bot._prompt_updating == {}


async def test_prompt_counter_failure_does_not_fail_submission(bot, db):
    thread = make_thread()
    await bot.on_thread_create(thread)
    prompt_id = db.get_mission(1)["prompt_message_id"]
    thread.get_partial_message(prompt_id).edit.side_effect = http_error(discord.NotFound, 404)

    interaction = await submit(bot, thread, user_id=10)
    assert reply(interaction) == texts.SAVED


async def test_resummary_replaces_old_report_messages(bot, db):
    report_thread = make_thread(thread_id=900, parent_id=800, name="Admin AAR")
    db.save_settings(GUILD_ID, FORUM_ID, manager_role_id=MANAGER_ROLE_ID, report_channel_id=900)
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    say(thread, "První komentář", author_id=10)

    first = make_interaction(thread, admin=True)
    first.guild.get_channel_or_thread.return_value = report_thread
    await bot.summarize_mission(first)
    assert reply(first) == texts.SUMMARY_SENT_TO_CHANNEL.format(channel=900)
    assert thread.send.await_count == 1  # only the rating, never the summary
    first_report_ids = db.get_report_message_ids(1)
    assert len(first_report_ids) == 2  # statistics + analysis

    # Reopen keeps old report IDs until a new report replaces them.
    await bot.reopen_mission(make_interaction(thread, admin=True))
    assert db.get_report_message_ids(1) == first_report_ids

    # Simulate one old message already manually deleted; the other must still be deleted.
    report_thread.get_partial_message(first_report_ids[0]).delete.side_effect = http_error(
        discord.NotFound, 404
    )
    await submit(bot, thread, user_id=11)
    second = make_interaction(thread, admin=True)
    second.guild.get_channel_or_thread.return_value = report_thread
    await bot.summarize_mission(second)
    assert reply(second) == texts.SUMMARY_SENT_TO_CHANNEL.format(channel=900)

    for old_id in first_report_ids:
        report_thread.posts[old_id].delete.assert_awaited_once()
    second_report_ids = db.get_report_message_ids(1)
    assert len(second_report_ids) == 2
    assert set(second_report_ids).isdisjoint(first_report_ids)


async def test_failed_resummary_keeps_old_report_messages(bot, db):
    report_thread = make_thread(thread_id=900, parent_id=800, name="Admin AAR")
    db.save_settings(GUILD_ID, FORUM_ID, manager_role_id=MANAGER_ROLE_ID, report_channel_id=900)
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    first = make_interaction(thread, admin=True)
    first.guild.get_channel_or_thread.return_value = report_thread
    await bot.summarize_mission(first)
    assert reply(first) == texts.SUMMARY_SENT_TO_CHANNEL.format(channel=900)
    old_ids = db.get_report_message_ids(1)
    assert len(old_ids) == 2  # statistics + no-comments notice

    await bot.reopen_mission(make_interaction(thread, admin=True))
    report_thread.send.side_effect = http_error(discord.Forbidden, 403)
    failed = make_interaction(thread, admin=True)
    failed.guild.get_channel_or_thread.return_value = report_thread
    await bot.summarize_mission(failed)
    assert reply(failed) == texts.SUMMARY_POST_FAILED
    assert all(msg_id not in report_thread.posts for msg_id in old_ids)
    assert db.get_report_message_ids(1) == old_ids


async def test_anonymous_comment_modal_posts_anonymously_and_stores_author(bot, db, monkeypatch):
    seen = {}

    async def spy(comments, **kwargs):
        seen["comments"] = list(comments)
        return ANALYSIS

    monkeypatch.setattr(openrouter, "summarize", spy)
    thread = make_thread()
    await bot.on_thread_create(thread)
    prompt_id = db.get_mission(1)["prompt_message_id"]

    await submit(bot, thread, user_id=10)
    prompt = thread.posts[prompt_id]
    assert prompt.edit.await_count == 1

    # Open comment modal and submit two comments from user 10, plus one from user 20.
    opened = make_interaction(thread, user_id=10, name="Alice")
    await bot.open_comment_form(opened)
    modal = opened.response.send_modal.await_args.args[0]
    modal.comment._value = "Skvělé velení čety"
    comment_interaction = make_interaction(thread, user_id=10, name="Alice")
    await modal.on_submit(comment_interaction)
    assert reply(comment_interaction) == texts.COMMENT_SAVED

    await bot.submit_comment(make_interaction(thread, user_id=10, name="Alice"), 1, "Druhý postřeh")
    await bot.submit_comment(make_interaction(thread, user_id=20, name="Bob"), 1, "Dobré tempo")

    # Comments do not increment the rating counter on the prompt.
    assert prompt.edit.await_count == 1

    # Public embeds are anonymous; database keeps real author names.
    comment_posts = [e for e in sent_embeds(thread) if e.get("author", {}).get("name") == texts.ANONYMOUS_COMMENT]
    assert len(comment_posts) == 3
    assert "Alice" not in str(comment_posts) and "Bob" not in str(comment_posts)
    stored = db.list_comments(1)
    assert [(r["user_id"], r["user_name"], r["content"]) for r in stored] == [
        (10, "Alice", "Skvělé velení čety"),
        (10, "Alice", "Druhý postřeh"),
        (20, "Bob", "Dobré tempo"),
    ]

    # Summary groups comments by anonymous author (2 players, not 3).
    await summarize(bot, thread)
    assert seen["comments"] == [
        "Skvělé velení čety\n\nDruhý postřeh",
        "Dobré tempo",
    ]


async def test_anonymous_comment_rejected_when_empty_or_closed(bot, db):
    thread = make_thread()
    await submit(bot, thread, user_id=10)
    empty = make_interaction(thread, user_id=10)
    await bot.submit_comment(empty, 1, "   ")
    assert reply(empty) == texts.COMMENT_EMPTY

    await summarize(bot, thread)
    closed_open = make_interaction(thread, user_id=10)
    await bot.open_comment_form(closed_open)
    assert reply(closed_open) == texts.CLOSED

    closed_submit = make_interaction(thread, user_id=10)
    await bot.submit_comment(closed_submit, 1, "Pozdní komentář")
    assert reply(closed_submit) == texts.CLOSED
