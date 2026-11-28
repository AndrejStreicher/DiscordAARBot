"""Command and form behaviour, with Discord objects replaced by mocks."""

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from aarbot import openrouter, texts
from aarbot.ui import RateView, RatingModal

from .conftest import MANAGER_ROLE_ID, make_interaction, make_thread, ratings, reply

ANALYSIS = openrouter.Analysis(["dobré"], ["horší"], ["téma"], ["rada"], "celkem fajn")


@pytest.fixture(autouse=True)
def no_real_waiting(monkeypatch):
    async def summarize(comments, **kwargs):
        return openrouter.Analysis(["dobré"], ["horší"], ["téma"], ["rada"], "celkem fajn")

    monkeypatch.setattr(openrouter, "summarize", summarize)


def fill(modal, comment="Super", **values):
    """Set the form values the way Discord does on submit."""
    for key, value in ratings(**values).items():
        modal.ratings[key]._values = [str(value)]
    modal.comment._value = comment


async def open_form(bot, thread, **who):
    interaction = make_interaction(thread, **who)
    await bot.open_form(interaction)
    return interaction


async def submit(bot, thread, user_id=10, comment="Super", **values):
    opened = await open_form(bot, thread, user_id=user_id)
    modal = opened.response.send_modal.await_args.args[0]
    fill(modal, comment, **values)
    interaction = make_interaction(thread, user_id=user_id)
    await modal.on_submit(interaction)
    return interaction


async def summarize(bot, thread, **who):
    interaction = make_interaction(thread, **({"admin": True} | who))
    await bot.summarize_mission(interaction)
    return interaction


def sent_text(thread):
    return str([c.kwargs["embed"].to_dict() for c in thread.send.await_args_list])


async def test_form_fits_discord_limits(bot):
    payload = RatingModal(bot, 1).to_dict()
    assert len(payload["components"]) == 5
    assert len(payload["title"]) <= 45
    for label in payload["components"]:
        assert len(label["label"]) <= 45 and len(label["description"]) <= 100
    assert len(payload["components"][0]["component"]["options"]) == 10


async def test_button_is_persistent(bot):
    assert RateView(bot).is_persistent()
    assert len(texts.PROMPT) < 1900


def test_commands_and_intents(bot):
    assert sorted(c.name for c in bot.tree.get_commands()) == ["aar", "aar-reopen", "aar-summary"]
    for command in bot.tree.get_commands():
        assert len(command.to_dict(bot.tree)["description"]) <= 100
    assert not (bot.intents.members or bot.intents.message_content or bot.intents.presences)


@pytest.mark.parametrize("method", ["open_form", "summarize_mission", "reopen_mission"])
@pytest.mark.parametrize(
    "channel", [make_thread(parent_id=999), MagicMock(spec=discord.TextChannel)]
)
async def test_commands_only_work_in_the_configured_forum(bot, db, method, channel):
    interaction = make_interaction(channel, admin=True)
    await getattr(bot, method)(interaction)
    assert reply(interaction) == texts.WRONG_PLACE
    assert db.get_mission(1) is None


async def test_submit_then_edit(bot, db):
    thread = make_thread()
    assert reply(await submit(bot, thread, design=4)) == texts.SAVED

    opened = await open_form(bot, thread)
    modal = opened.response.send_modal.await_args.args[0]
    assert [o.value for o in modal.ratings["design"].options if o.default] == ["4"]
    assert modal.comment.default == "Super"

    assert reply(await submit(bot, thread, design=9)) == texts.UPDATED
    assert [r["design"] for r in db.list_submissions(1)] == [9]
    thread.send.assert_not_awaited()  # individual submissions stay private


async def test_submission_parsed_from_a_discord_payload(bot, db):
    """Run the library's own parsing of what Discord sends on submit."""
    thread = make_thread()
    modal = (await open_form(bot, thread)).response.send_modal.await_args.args[0]
    components = [
        {"type": 18, "component": {"type": 3, "custom_id": s.custom_id, "values": [str(v)]}}
        for s, v in zip(modal.ratings.values(), (2, 3, 4, 5))
    ]
    components.append(
        {
            "type": 18,
            "component": {"type": 4, "custom_id": modal.comment.custom_id, "value": " Ahoj "},
        }
    )
    interaction = make_interaction(thread)
    await modal._scheduled_task(interaction, components, {})
    assert reply(interaction) == texts.SAVED
    row = db.get_submission(1, 10)
    assert [row[k] for k in ratings()] == [2, 3, 4, 5] and row["comment"] == "Ahoj"


@pytest.mark.parametrize(
    "name, expected",
    [("aar", None), ("aar-summary", texts.NO_SUBMISSIONS), ("aar-reopen", texts.NOT_CLOSED)],
)
async def test_slash_commands_reach_their_handlers(bot, name, expected):
    interaction = make_interaction(make_thread(), admin=True)
    await bot.tree.get_command(name)._do_call(interaction, {})
    if expected is None:
        interaction.response.send_modal.assert_awaited_once()
    else:
        assert reply(interaction) == expected


async def test_startup_registers_commands_on_the_forum_server(bot, monkeypatch):
    forum = MagicMock(spec=discord.ForumChannel)
    forum.guild.id = 7
    monkeypatch.setattr(bot, "fetch_channel", AsyncMock(return_value=forum))
    sync = AsyncMock(return_value=[1, 2, 3])
    monkeypatch.setattr(bot.tree, "sync", sync)
    await bot.setup_hook()
    assert sync.await_args.kwargs["guild"].id == 7
    assert len(bot.tree.get_commands(guild=discord.Object(id=7))) == 3
    assert len(bot.persistent_views) == 1


async def test_startup_rejects_a_channel_that_is_not_a_forum(bot, monkeypatch):
    channel = MagicMock(spec=discord.TextChannel)
    monkeypatch.setattr(bot, "fetch_channel", AsyncMock(return_value=channel))
    with pytest.raises(RuntimeError, match="not point to a forum"):
        await bot.setup_hook()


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
    await submit(bot, thread, user_id=10, comment="První")
    await submit(bot, thread, user_id=11, comment="Druhý")

    assert reply(await summarize(bot, thread)) == texts.SUMMARY_DONE
    assert thread.send.await_count == 3  # numbers, analysis, comments
    text = sent_text(thread)
    assert all(word in text for word in ("Počet hodnocení: 2", "celkem fajn", "První", "Player"))
    assert reply(await open_form(bot, thread, user_id=12)) == texts.CLOSED
    assert reply(await summarize(bot, thread)) == texts.ALREADY_SUMMARIZED

    reopened = make_interaction(thread, admin=True)
    await bot.reopen_mission(reopened)
    assert reply(reopened) == texts.REOPENED
    await submit(bot, thread, user_id=12)
    assert len(db.list_submissions(1)) == 3
    assert reply(await summarize(bot, thread)) == texts.SUMMARY_DONE


async def test_summary_only_includes_its_own_mission(bot):
    one, two = make_thread(1, name="OP One"), make_thread(2, name="OP Two")
    await submit(bot, one, comment="jen-jedna")
    await submit(bot, two, comment="jen-dva")
    await summarize(bot, one)
    assert "jen-jedna" in sent_text(one) and "jen-dva" not in sent_text(one)
    two.send.assert_not_awaited()


async def test_mission_is_closed_before_ai_runs(bot, db, monkeypatch):
    thread = make_thread()
    await submit(bot, thread)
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
    await submit(bot, thread, comment="Můj komentář")
    assert reply(await summarize(bot, thread)) == texts.SUMMARY_DONE
    text = sent_text(thread)
    assert texts.AI_FAILED in text and "8,0/10" in text and "Můj komentář" in text
    assert db.get_mission(1)["report_posted_at"]


async def test_unconfigured_ai_is_not_called(bot, monkeypatch):
    bot.config = replace(bot.config, openrouter_api_key="")
    call = AsyncMock()
    monkeypatch.setattr(openrouter, "summarize", call)
    thread = make_thread()
    await submit(bot, thread)
    await summarize(bot, thread)
    call.assert_not_awaited()
    assert texts.AI_FAILED in sent_text(thread)


async def test_no_comments_skips_ai(bot, monkeypatch):
    call = AsyncMock()
    monkeypatch.setattr(openrouter, "summarize", call)
    thread = make_thread()
    await submit(bot, thread, comment="   ")
    await summarize(bot, thread)
    call.assert_not_awaited()
    assert texts.NO_COMMENTS in sent_text(thread)


async def test_single_comment_has_no_themes(bot):
    thread = make_thread()
    await submit(bot, thread)
    await summarize(bot, thread)
    assert texts.NO_THEMES in sent_text(thread)


async def test_failed_post_can_be_retried(bot, db):
    thread = make_thread()
    await submit(bot, thread)
    response = MagicMock(status=403, reason="Forbidden")
    thread.send.side_effect = discord.Forbidden(response, "missing permissions")
    assert reply(await summarize(bot, thread)) == texts.SUMMARY_POST_FAILED
    mission = db.get_mission(1)
    assert mission["status"] == "closed" and mission["report_posted_at"] is None

    thread.send.side_effect = None
    assert reply(await summarize(bot, thread)) == texts.SUMMARY_DONE


async def test_new_thread_gets_one_button_with_role_ping(bot, db):
    bot.config = replace(bot.config, ping_role_id=42)
    thread = make_thread()
    await bot.on_thread_create(thread)
    await bot.on_thread_create(thread)
    thread.send.assert_awaited_once()
    call = thread.send.await_args
    assert call.args[0].startswith("<@&42>")
    assert [r.id for r in call.kwargs["allowed_mentions"].roles] == [42]
    assert call.kwargs["allowed_mentions"].everyone is False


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
