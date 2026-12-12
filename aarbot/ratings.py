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


# A Discord popup holds five fields: these five use all available slots.
CATEGORIES = (
    Category("design", "Design mise", "Briefing, cíle, příběh, atmosféra", True),
    Category("enemies", "Nepřátelé", "Počty, rozmístění, chování, náročnost", True),
    Category("tempo", "Tempo", "Poměr akce, přesunů a čekání", True),
    Category("platoon_leader", "Velitel čety", "Vedení, komunikace, rozhodování, organizace", True),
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

    totals: dict[str, int] = {}
    counts: dict[str, int] = {}
    averages: dict[str, Decimal] = {}
    for c in CATEGORIES:
        values = [s[c.key] for s in submissions if s[c.key] is not None]
        if values:
            totals[c.key] = sum(values)
            counts[c.key] = len(values)
            averages[c.key] = _average(totals[c.key], counts[c.key])

    scored = [c for c in CATEGORIES if c.in_overall and c.key in totals]
    overall = _average(sum(totals[c.key] for c in scored), sum(counts[c.key] for c in scored))

    present = [c for c in CATEGORIES if c.key in averages]
    best = max(averages.values())
    worst = min(averages.values())
    if best == worst:
        highest, lowest = [], []
    else:
        highest = [c for c in present if averages[c.key] == best]
        lowest = [c for c in present if averages[c.key] == worst]

    return Statistics(count, averages, overall, highest, lowest)
