"""Build the Discord embeds of player ratings and mission reports.

Each embed returned here is sent as its own message, which keeps every message
within Discord's limits (4096 characters of description, 6000 per message).
"""

import re
from collections.abc import Mapping, Sequence
from decimal import Decimal

import discord

from . import texts
from .openrouter import Analysis
from .ratings import CATEGORIES, Category, Statistics

DESCRIPTION_LIMIT = 4000
TITLE_LIMIT = 256
COLOUR = discord.Colour.dark_green()
# A "[" preceded by no backslash, or by pairs of them (which escape each other).
_UNESCAPED_BRACKET = re.compile(r"(?<!\\)((?:\\\\)*)\[")


def _score(value: Decimal) -> str:
    return f"{str(value).replace('.', ',')}/10"


def _names(categories: Sequence[Category], stats: Statistics) -> str:
    if not categories:
        return texts.ALL_EQUAL
    return "\n".join(f"{c.label} ({_score(stats.averages[c.key])})" for c in categories)


def _safe(text: str) -> str:
    """Neutralise Markdown, masked links and mentions in untrusted text."""
    escaped = discord.utils.escape_markdown(text)
    # escape_markdown misses some masked links (a second one right after another,
    # or one next to a URL), so escape every "[" that is not escaped already.
    escaped = _UNESCAPED_BRACKET.sub(r"\1\\[", escaped)
    return discord.utils.escape_mentions(escaped)


def _split_block(block: str, limit: int) -> list[str]:
    pieces = []
    while len(block) > limit:
        cut = block.rfind("\n", 0, limit)
        if cut <= 0:
            cut = block.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
            # Do not separate an escaping backslash from its character.
            while cut > 1 and block[cut - 1] == "\\":
                cut -= 1
        pieces.append(block[:cut].rstrip())
        block = block[cut:].lstrip()
    if block:
        pieces.append(block)
    return pieces


def split_blocks(blocks: Sequence[str], limit: int = DESCRIPTION_LIMIT) -> list[str]:
    """Pack blocks into as few chunks as possible, each at most ``limit`` long."""
    chunks: list[str] = []
    current = ""
    for block in blocks:
        for piece in _split_block(block, limit):
            candidate = f"{current}\n\n{piece}" if current else piece
            if len(candidate) <= limit:
                current = candidate
            else:
                chunks.append(current)
                current = piece
    if current:
        chunks.append(current)
    return chunks


def _text_embeds(title: str, blocks: Sequence[str]) -> list[discord.Embed]:
    chunks = split_blocks(blocks)
    return [
        discord.Embed(
            title=title if index == 0 else f"{title} {texts.CONTINUED}",
            description=chunk,
            colour=COLOUR,
        )
        for index, chunk in enumerate(chunks)
    ]


def submission_embed(submission: Mapping, avatar_url: str | None = None) -> discord.Embed:
    """One player's rating, posted anonymously in the mission thread."""
    comment = submission["comment"]
    embed = discord.Embed(description=_safe(comment) if comment else None, colour=COLOUR)
    embed.set_author(name=texts.ANONYMOUS_RATING)
    for category in CATEGORIES:
        value = submission[category.key]
        if value is not None:
            embed.add_field(name=category.label, value=f"**{value}/10**")
    return embed


def anonymous_comment_embed(content: str) -> discord.Embed:
    """One player's comment, posted anonymously in the mission thread."""
    embed = discord.Embed(description=_safe(content), colour=COLOUR)
    embed.set_author(name=texts.ANONYMOUS_COMMENT)
    return embed


def statistics_embed(
    mission_title: str, stats: Statistics, comment_count: int
) -> discord.Embed:
    title = texts.REPORT_TITLE.format(title=mission_title)[:TITLE_LIMIT]
    embed = discord.Embed(title=title, colour=COLOUR)
    embed.add_field(
        name=texts.PARTICIPATION,
        value=texts.PARTICIPANT_COUNT.format(
            count=stats.participants, comments=comment_count
        ),
        inline=False,
    )
    embed.add_field(
        name=texts.AVERAGES,
        value="\n".join(
            f"{c.label}: **{_score(stats.averages[c.key])}**"
            for c in CATEGORIES
            if c.key in stats.averages
        ),
        inline=False,
    )
    scored = ", ".join(c.label for c in CATEGORIES if c.in_overall and c.key in stats.averages)
    embed.add_field(
        name=texts.OVERALL_SCORE,
        value=f"**{_score(stats.overall)}**\n{texts.OVERALL_NOTE.format(categories=scored)}",
        inline=False,
    )
    embed.add_field(name=texts.HIGHEST, value=_names(stats.highest, stats))
    embed.add_field(name=texts.LOWEST, value=_names(stats.lowest, stats))
    return embed


def analysis_embeds(analysis: Analysis) -> list[discord.Embed]:
    def section(heading: str, items: Sequence[str], empty: str) -> list[str]:
        lines = [f"• {_safe(item)}" for item in items] or [empty]
        return ["\n".join([f"**{heading}**", *lines])]

    blocks = [
        *section(texts.POSITIVES, analysis.positives, texts.NO_ITEMS),
        *section(texts.IMPROVEMENTS, analysis.improvements, texts.NO_ITEMS),
        *section(texts.THEMES, analysis.themes, texts.NO_THEMES),
        *section(texts.RECOMMENDATIONS, analysis.recommendations, texts.NO_ITEMS),
        f"**{texts.ASSESSMENT}**\n{_safe(analysis.overall)}",
        f"*{texts.AI_DISCLAIMER}*",
    ]
    return _text_embeds(texts.ANALYSIS_TITLE, blocks)


def notice_embed(message: str) -> discord.Embed:
    return discord.Embed(title=texts.ANALYSIS_TITLE, description=message, colour=COLOUR)


def comment_embeds(submissions: Sequence[Mapping]) -> list[discord.Embed]:
    """Comments that players cannot already read in their own posts, anonymised."""
    blocks = [
        _safe(s["comment"])
        for s in submissions
        if s["comment"] and not s["published"]
    ]
    return _text_embeds(texts.COMMENTS_TITLE, blocks)


def history_embed(entries: Sequence[tuple[Mapping, Statistics]]) -> discord.Embed:
    """Overview of recent missions with their overall and performance scores."""
    if not entries:
        return discord.Embed(title=texts.HISTORY_TITLE, description=texts.NO_HISTORY, colour=COLOUR)
    lines = []
    for mission, stats in entries:
        perf = stats.averages.get("performance")
        details = [f"Výkon {_score(perf)}"] if perf is not None else []
        details.append(f"{stats.participants} hodnocení")
        if mission["status"] == "open":
            details.append(f"*{texts.HISTORY_OPEN}*")
        lines.append(
            f"• **{_safe(mission['title'])}** — **{_score(stats.overall)}** ({' · '.join(details)})"
        )
    description = "\n".join(lines)[:DESCRIPTION_LIMIT]
    return discord.Embed(title=texts.HISTORY_TITLE, description=description, colour=COLOUR)
