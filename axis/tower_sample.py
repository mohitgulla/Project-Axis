"""Made-up data for the Axis Tower tabs with no real data yet. Every name and figure is invented.

Each function returns what one tab shows. `sample` puts the "Sample data" label on the tab.
Code here calculates every total and share, so the app only has to show them.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

DAY = 86_400


def _tab(hours_old: int, **body: object) -> dict[str, object]:
    as_of = datetime.now(UTC) - timedelta(hours=hours_old)
    return {
        "sample": True,
        "as_of": as_of.isoformat(timespec="seconds"),
        "cadence_s": DAY,
        **body,
    }


def _ratio(part: int, whole: int) -> Decimal:
    return (Decimal(part) / Decimal(whole)).quantize(Decimal("0.0001"))


def _shares(rows: list[tuple[str, int]]) -> list[dict[str, object]]:
    total = sum(value for _, value in rows)
    return [
        {"name": name, "value": Decimal(value), "share": _ratio(value, total)}
        for name, value in rows
    ]


def investments() -> dict[str, object]:
    categories = [("Stock funds", 45_000), ("Single stocks", 18_000), ("Bonds", 12_000)]
    holdings = [
        ("Sample Index Fund", "Stock funds", "0001", 30_000, 25_000),
        ("Example Growth Fund", "Stock funds", "0003", 15_000, 12_500),
        ("Example Company", "Single stocks", "0001", 18_000, 20_000),
        ("Sample Bond Fund", "Bonds", "0001", 12_000, 12_000),
    ]
    value = sum(row[3] for row in holdings)
    cost = sum(row[4] for row in holdings)
    return _tab(
        3,
        total=Decimal(value),
        gain=Decimal(value - cost),
        gain_share=_ratio(value - cost, cost),
        categories=_shares(categories),
        holdings=[
            {
                "name": name,
                "category": category,
                "last4": last4,
                "value": Decimal(worth),
                "gain": Decimal(worth - paid),
                "gain_share": _ratio(worth - paid, paid),
            }
            for name, category, last4, worth, paid in holdings
        ],
    )


def credit_cards() -> dict[str, object]:
    cards = [
        ("Sample Travel Card", "0004", "Example Miles", 40_000),
        ("Sample Everyday Card", "0005", "Example Points", 25_000),
        ("Sample Store Card", "0006", "Example Points", 10_000),
    ]
    programs: dict[str, int] = {}
    for _, _, program, points in cards:
        programs[program] = programs.get(program, 0) + points
    return _tab(
        6,
        points=sum(row[3] for row in cards),
        programs=_shares(list(programs.items())),
        cards=[
            {"name": name, "last4": last4, "program": program, "points": points}
            for name, last4, program, points in cards
        ],
    )


def ops() -> dict[str, object]:
    now = datetime.now(UTC)
    # One source is old on purpose, to show how old data is marked.
    sources = [("Sample broker", 2), ("Sample bank", 20), ("Sample card points", 24 * 6)]
    return _tab(
        0,
        sources=[
            {
                "name": name,
                "at": (now - timedelta(hours=hours)).isoformat(timespec="seconds"),
                "cadence_s": DAY,
            }
            for name, hours in sources
        ],
        accounts=[
            {"name": "Sample Brokerage", "last4": "0001", "use": "In totals"},
            {"name": "Sample Roth IRA", "last4": "0003", "use": "Wash-sale matching only"},
        ],
    )


TABS: dict[str, Callable[[], dict[str, object]]] = {
    "investments": investments,
    "credit-cards": credit_cards,
    "ops": ops,
}
