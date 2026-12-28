"""The rest of your draft, filled in so the lineup simulation scores finished rosters.

Each of your later picks takes the best player still likely to be on the board then (odds
of at least LASTS from the current pick, see availability), by expected playoff points:
points per game times his team's expected playoff games. Once a position has a player for
each lineup slot it can fill, each more at it counts DEPTH_DECAY times as much as the one
before, so a second quarterback waits behind a starting receiver. A player who would break
a position limit, or leave too few picks for another position's minimum, is passed over.

It's a plausible rest of the draft rather than a forecast of it. The same rule fills the
draft for every candidate, so what separates candidates is how each changes what's left to
fill: a third receiver who pushes a strong running back off your later picks adds less than
his own points suggest.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fantasy_api.best_ball.availability import AdpSpread, availability
from fantasy_api.best_ball.combos import lineup
from fantasy_api.best_ball.lineup_sim import FuturePick
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.suggestions import (
    PositionLimit,
    capped_reason,
    draft_rounds,
    limit_position,
)
from fantasy_api.sources.google_sheet import PlayerInfo

LASTS = 0.5
DEPTH_DECAY = 0.5


@dataclass(frozen=True)
class DraftPlan:
    platform: Platform
    picks: Sequence[int]  # your picks after the current one, by overall number
    current_pick: int
    spread: AdpSpread
    limits: Mapping[str, PositionLimit]


def fill_picks(
    plan: DraftPlan,
    team: Sequence[PlayerInfo],
    pool: Sequence[PlayerInfo],
    value: Mapping[PlayerInfo, float],
) -> list[tuple[FuturePick, PlayerInfo]]:
    """The players the team would take at each later pick, most needed points first."""
    rounds = draft_rounds(plan.platform)
    slots = lineup(plan.platform)
    counts = Counter(limit_position(plan.platform, info.position) for info in team)
    size = len(team)
    pool = [info for info in pool if value.get(info, 0.0) > 0 and info not in team]
    filled = []
    for pick in plan.picks:
        if size >= rounds:
            break
        best: PlayerInfo | None = None
        best_value = 0.0
        for info in pool:
            position = limit_position(plan.platform, info.position)
            starters = sum(position in slot for slot in slots)
            needed = value[info] * DEPTH_DECAY ** max(0, counts[position] - starters + 1)
            if needed <= best_value:
                continue
            if capped_reason(position, counts, plan.limits, rounds - size) is not None:
                continue
            if availability(info.goes_at, plan.current_pick, pick, plan.spread) < LASTS:
                continue
            best, best_value = info, needed
        if best is None:
            break
        pool.remove(best)
        counts[limit_position(plan.platform, best.position)] += 1
        size += 1
        filled.append((FuturePick(pick=pick, name=best.name, position=best.position), best))
    return filled
