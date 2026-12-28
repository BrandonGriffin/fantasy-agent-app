"""ADP over time: each new list from the playoff sheet's ADP tabs, and how players moved.

A site's list is saved when it differs from the last one saved, dated when the sheet was
read, so a move is dated when it was first seen here rather than when the site made it.
A list under half the size of the last one is taken as half pasted and left out.

Lists recovered from the suggestion log hold only the players suggested at the time, so
they're marked incomplete: they count as history but are never compared as a whole list.

An ADP past the draft's last pick means the site's drafters don't take him, and the number
itself can be a stand-in (Underdog's went from 60 to 100), so moves are measured no later
than the last pick.

A player who just moved tends to go a little further the same way: in 274 picks from five
DraftKings playoff drafts in December 2026, players went 0.23 (standard error 0.06) of
their last move past their ADP. expected_pick carries CARRY of it, up to MAX_CARRY picks.
"""

import json
import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from fantasy_api import normalize

logger = logging.getLogger(__name__)

TREND_WINDOW = timedelta(days=14)
MAX_AGE = timedelta(days=30)  # older lists are another stretch of the season
MIN_LIST_SHARE = 0.5
MIN_MOVE = 1.0  # picks; a smaller move leaves the score alone
MOVE_SCALE = 12.0  # an early ADP is taken as at least this, so a pick or two isn't a big share
TREND_WEIGHT = 0.25
CARRY = 0.2
MAX_CARRY = 5.0


@dataclass(frozen=True)
class AdpPrice:
    name: str
    position: str
    nfl_team: str
    adp: float


@dataclass(frozen=True)
class AdpList:
    source: str  # the site
    taken_at: datetime  # when the sheet it's from was read
    prices: dict[str, AdpPrice]  # by the sheet's player key
    complete: bool = True  # False when recovered from the suggestion log


@dataclass(frozen=True)
class AdpPoint:
    taken_at: datetime
    adp: float


@dataclass(frozen=True)
class AdpTrend:
    """How a player's ADP moved, in picks: above 0 is rising, going earlier than before."""

    rise: float  # since the first list in the trend window
    last_rise: float  # since the list before the latest
    history: tuple[AdpPoint, ...]  # what rise is measured over, oldest first


def is_new(prices: Mapping[str, AdpPrice], last: AdpList | None) -> bool:
    """Whether a site's prices are a list worth saving after the last complete one."""
    if not prices:
        return False
    if last is None:
        return True
    if len(prices) < MIN_LIST_SHARE * len(last.prices):
        logger.warning(
            "not saving %s ADP: %d players, down from %d",
            last.source,
            len(prices),
            len(last.prices),
        )
        return False
    return _adps(prices) != _adps(last.prices)


def last_complete(lists: Iterable[AdpList]) -> AdpList | None:
    return max(
        (found for found in lists if found.complete),
        key=lambda found: found.taken_at,
        default=None,
    )


def trends(lists: Iterable[AdpList], draft_picks: int) -> dict[str, AdpTrend]:
    """Each player's move up to the last complete list, by player key, in a draft with that
    many picks; players it's the first to price have none."""
    ordered = sorted(lists, key=lambda found: found.taken_at)
    latest = last_complete(ordered)
    if latest is None:
        return {}
    earlier = [
        found for found in ordered if latest.taken_at - MAX_AGE <= found.taken_at < latest.taken_at
    ]
    while earlier and not earlier[-1].complete and _agree(earlier[-1].prices, latest.prices):
        earlier.pop()  # the latest list itself, as recovered from the log
    moved = {}
    for key, price in latest.prices.items():
        now = min(price.adp, draft_picks)
        points = [
            AdpPoint(found.taken_at, min(found.prices[key].adp, draft_picks))
            for found in earlier
            if key in found.prices
        ]
        if not points:
            continue
        recent = [
            point for point in points if point.taken_at >= latest.taken_at - TREND_WINDOW
        ] or points[-1:]
        moved[key] = AdpTrend(
            rise=recent[0].adp - now,
            last_rise=points[-1].adp - now,
            history=(*recent, AdpPoint(latest.taken_at, now)),
        )
    return moved


def trend_factor(trend: AdpTrend | None, weight: float) -> float:
    """What a score is multiplied by: above 1 for a riser, below 1 for a faller, by the
    share of his ADP he moved."""
    if trend is None or abs(trend.rise) < MIN_MOVE:
        return 1.0
    now = trend.history[-1].adp
    return 1 + weight * trend.rise / max(now, now + trend.rise, MOVE_SCALE)


def expected_pick(adp: float, trend: AdpTrend | None) -> float:
    """Where he's likely to go now: his ADP carried a little further along its last move."""
    if trend is None:
        return adp
    carried = max(-MAX_CARRY, min(MAX_CARRY, CARRY * trend.last_rise))
    return max(1.0, adp - carried)


def lists_from_logs(source: str, responses: Iterable[str]) -> list[AdpList]:
    """The lists behind logged suggestion responses for one site, oldest first.

    Responses are grouped by when their sheet was read, and neighboring reads merged until
    a player's ADP differs, which marks a new list.
    """
    reads: dict[datetime, dict[str, AdpPrice]] = {}
    for response in responses:
        body = json.loads(response)
        prices = reads.setdefault(datetime.fromisoformat(body["fetched_at"]), {})
        for suggestion in body["suggestions"]:
            if suggestion.get("adp"):
                prices[normalize.player_name(suggestion["name"])] = AdpPrice(
                    name=suggestion["name"],
                    position=suggestion["position"],
                    nfl_team=suggestion["nfl_team"],
                    adp=suggestion["adp"],
                )
    lists: list[AdpList] = []
    for taken_at, prices in sorted(reads.items()):
        if not prices:
            continue
        if lists and _agree(lists[-1].prices, prices):
            lists[-1].prices.update(prices)
        else:
            lists.append(AdpList(source, taken_at, dict(prices), complete=False))
    return lists


def recoverable(found: Sequence[AdpList], saved: Sequence[AdpList]) -> list[AdpList]:
    """The recovered lists to save: those older than the first saved list, so running the
    recovery again adds nothing."""
    first = min((kept.taken_at for kept in saved), default=None)
    return [old for old in found if first is None or old.taken_at < first]


def _agree(one: Mapping[str, AdpPrice], other: Mapping[str, AdpPrice]) -> bool:
    return all(one[key].adp == other[key].adp for key in one.keys() & other.keys())


def _adps(prices: Mapping[str, AdpPrice]) -> dict[str, float]:
    return {key: price.adp for key, price in prices.items()}
