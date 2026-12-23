"""How often a player's team would knock out, or be knocked out by, one you already have.

Two teams that meet in the Wild Card round can't both play again, so a roster built on both
is sure to lose one of them after a week. The simulated playoffs (lineup_sim) give the odds
of each meeting, bracket included: 2v7, 3v6 and 4v5, then the 1 seed against the lowest seed
left. Only the Wild Card odds discount a score; the Divisional ones are for show.
"""

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from fantasy_api.best_ball.lineup_sim import PlayoffSamples

WILD_CARD = 0
DIVISIONAL = 1


@dataclass(frozen=True)
class Clash:
    team: str  # a team on the roster
    wild_card: float  # odds the player's team meets it in the Wild Card round
    divisional: float  # and in the Divisional round


def clashes(samples: PlayoffSamples, roster_teams: Iterable[str]) -> dict[str, tuple[Clash, ...]]:
    """Each team's odds of meeting the roster's teams in the first two rounds, likeliest
    first; teams that never do are left out."""
    index = {team: i for i, team in enumerate(samples.teams)}
    held = sorted(set(roster_teams) & index.keys())
    wild_card = {team: _met(samples, WILD_CARD, index[team]) for team in held}
    divisional = {team: _met(samples, DIVISIONAL, index[team]) for team in held}
    found: dict[str, tuple[Clash, ...]] = {}
    for team, column in index.items():
        met = [
            Clash(other, float(wild_card[other][column]), float(divisional[other][column]))
            for other in held
        ]
        met = [clash for clash in met if clash.wild_card > 0 or clash.divisional > 0]
        if met:
            met.sort(key=lambda clash: (-clash.wild_card, -clash.divisional, clash.team))
            found[team] = tuple(met)
    return found


def _met(samples: PlayoffSamples, week: int, column: int) -> np.ndarray:
    """The share of runs in which the team plays each other team that week."""
    opponents = samples.opponent[:, week, column]
    counts = np.bincount(opponents[opponents >= 0].astype(np.intp), minlength=len(samples.teams))
    return counts / samples.runs


def clash_discount(met: Iterable[Clash], factor: float) -> float:
    """What a score is multiplied by: the factor if his team is sure to meet one of the
    roster's in the Wild Card round, 1 if it can't."""
    odds = min(1.0, sum(clash.wild_card for clash in met))
    return 1 - odds * (1 - factor)
