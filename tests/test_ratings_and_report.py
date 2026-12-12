import re
from decimal import Decimal

import pytest

from aarbot import ratings as stats_module
from aarbot import report
from aarbot.config import Config, ConfigError
from aarbot.openrouter import Analysis

from .conftest import ratings


def test_averages_overall_and_extremes():
    result = stats_module.calculate(
        [ratings(8, 6, 9, 2, 8), ratings(9, 7, 9, 3, 7), ratings(9, 7, 10, 3, 9)]
    )
    assert result.participants == 3
    assert result.averages == {
        "design": Decimal("8.7"),
        "enemies": Decimal("6.7"),
        "tempo": Decimal("9.3"),
        "platoon_leader": Decimal("8.0"),
        "performance": Decimal("2.7"),
    }
    # (26 + 20 + 28 + 24) / 12 = 8.166... -> 8.2; performance is excluded.
    assert result.overall == Decimal("8.2")
    assert [c.key for c in result.highest] == ["tempo"]
    assert [c.key for c in result.lowest] == ["performance"]


def test_legacy_submissions_without_platoon_leader_still_calculate():
    legacy = [ratings(8, 6, 9, 2, platoon_leader=None)]
    result = stats_module.calculate(legacy)
    assert "platoon_leader" not in result.averages
    assert result.overall == Decimal("7.7")
    embed = report.statistics_embed("OP Legacy", result, 0)
    assert "Velitel čety" not in str(embed.to_dict())


def test_halves_round_up():
    result = stats_module.calculate([ratings(design=7)] * 3 + [ratings(design=8)])
    assert result.averages["design"] == Decimal("7.3")


def test_ties_and_all_equal():
    tied = stats_module.calculate([ratings(9, 9, 4, 4, 7)])
    assert [c.key for c in tied.highest] == ["design", "enemies"]
    assert [c.key for c in tied.lowest] == ["tempo", "performance"]
    equal = stats_module.calculate([ratings(5, 5, 5, 5, 5)])
    assert equal.highest == [] and equal.lowest == []


def test_no_submissions_is_an_error():
    with pytest.raises(ValueError):
        stats_module.calculate([])


def test_statistics_embed_uses_czech_decimals():
    embed = report.statistics_embed("X" * 300, stats_module.calculate([ratings()]), 0)
    assert len(embed.title) <= 256
    assert "8,0/10" in str(embed.to_dict())


def assert_within_discord_limits(embeds):
    for embed in embeds:
        assert len(embed.description) <= 4096
        assert len(embed) <= 6000


def test_many_long_comments_are_split_without_loss():
    submissions = [
        {
            "user_name": f"Player{i}",
            "comment": f"start{i} " + "slovo " * 160 + f"end{i}",
            "published": 0,
        }
        for i in range(60)
    ]
    embeds = report.comment_embeds(submissions)
    assert len(embeds) > 1
    assert_within_discord_limits(embeds)
    text = " ".join(e.description for e in embeds)
    assert all(f"start{i} " in text and f"end{i}" in text for i in range(60))


@pytest.mark.parametrize("comment", ["x" * 12000, "*" * 12000, "a\n" * 6000])
def test_text_without_spaces_or_with_escapes_still_fits(comment):
    submission = {"user_name": "A", "comment": comment, "published": 0}
    assert_within_discord_limits(report.comment_embeds([submission]))


def test_comments_cannot_inject_mentions_or_links():
    submission = ratings() | {
        "user_name": "A",
        "comment": "@everyone [klik](https://example.test)",
        "published": 0,
    }
    [listed] = report.comment_embeds([submission])
    for embed in (listed, report.submission_embed(submission)):
        assert "@everyone" not in embed.description
        assert "\\[klik]" in embed.description


@pytest.mark.parametrize(
    "text",
    [
        "[a](https://one.test)[b](https://two.test)",
        "[a\n](https://example.test)",
        "[[a](https://one.test)](https://two.test)",
        "<https://one.test>[a](https://two.test)",
        "https://one.test/[a](https://two.test)",
        "\\[a](https://example.test)",
        "\\\\[a](https://example.test)",
        "https://one.test/\\\\[a](https://two.test)",
    ],
)
def test_every_link_bracket_is_escaped(text):
    submission = ratings() | {"user_name": "A", "comment": text}
    analysis = Analysis([text], [text], [text], [text], text)
    embeds = [report.submission_embed(submission), *report.analysis_embeds(analysis)]
    for embed in embeds:
        # A bracket is literal only after an odd number of backslashes.
        brackets = re.findall(r"(\\*)\[", embed.description)
        assert brackets
        assert all(len(backslashes) % 2 == 1 for backslashes in brackets)


@pytest.mark.parametrize("comment", ["*" * 1000, "[" * 1000])
def test_longest_possible_player_post_fits(comment):
    submission = ratings() | {"user_name": "N" * 32, "comment": comment}
    embed = report.submission_embed(submission)
    assert len(embed.description) <= 4096 and len(embed) <= 6000


def test_long_analysis_is_split():
    analysis = Analysis(["a " * 1500] * 3, ["b"], [], ["c"], "d")
    embeds = report.analysis_embeds(analysis)
    assert len(embeds) > 1
    assert_within_discord_limits(embeds)


def test_config_requires_only_the_token():
    with pytest.raises(ConfigError, match="DISCORD_TOKEN"):
        Config.from_env({})
    assert Config.from_env({"DISCORD_TOKEN": "t"}).database_path == "data/aar.sqlite3"


def test_config_defaults_and_secrets_hidden_from_repr():
    config = Config.from_env({"DISCORD_TOKEN": "secret-t", "OPENROUTER_API_KEY": "secret-k"})
    assert config.openrouter_base_url == "https://openrouter.ai/api/v1"
    assert config.ai_enabled is False  # no model chosen
    assert "secret" not in repr(config)
