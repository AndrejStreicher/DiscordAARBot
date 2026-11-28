"""Rating categories and the statistics computed from them."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal


@dataclass(frozen=True)
class Category:
    key: str  # also the column name in the submissions table
    label: str
    description: str
    in_overall: bool


# A Discord popup holds five fields: these four plus the comment box.
CATEGORIES = (
    Category("design", "Design mise", "Briefing, cíle, příběh, atmosféra", True),
    Category("enemies", "Nepřátelé", "Počty, rozmístění, chování, náročnost", True),
    Category("tempo", "Tempo", "Poměr akce, přesunů a čekání", True),
    # Performance depends heavily on hardware and server, so it is reported
    # separately and left out of the overall score.
    Category("performance", "Výkon", "FPS, desync, bugy", False),
)

MIN_RATING = 1
MAX_RATING = 10


@dataclass(frozen=True)
class Statistics:
    participants: int
    averages: dict[str, Decimal]  # category key -> average, one decimal place
    overall: Decimal
    highest: list[Category]  # several when tied, empty when all are equal
    lowest: list[Category]


def _average(total: int, count: int) -> Decimal:
    # Decimal with ROUND_HALF_UP so that 7.25 shows as 7.3, not 7.2.
    return (Decimal(total) / Decimal(count)).quantize(Decimal("0.1"), ROUND_HALF_UP)


def calculate(submissions: Sequence[Mapping]) -> Statistics:
    """Compute statistics. Each submission maps category keys to ratings."""
    count = len(submissions)
    if count == 0:
        raise ValueError("cannot calculate statistics without submissions")

    totals = {c.key: sum(s[c.key] for s in submissions) for c in CATEGORIES}
    averages = {key: _average(total, count) for key, total in totals.items()}
    scored = [c for c in CATEGORIES if c.in_overall]
    overall = _average(sum(totals[c.key] for c in scored), count * len(scored))

    best = max(averages.values())
    worst = min(averages.values())
    if best == worst:
        highest, lowest = [], []
    else:
        highest = [c for c in CATEGORIES if averages[c.key] == best]
        lowest = [c for c in CATEGORIES if averages[c.key] == worst]

    return Statistics(count, averages, overall, highest, lowest)
