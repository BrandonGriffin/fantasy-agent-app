"""How often a player's team and one you already have would both get the bye.

A bye team scores nothing in the Wild Card round, when a pod's first round is decided, so
players from both 1 seeds leave two groups idle at once. Two teams in one conference can't
both have the bye, so only the other conference's teams count against a player.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass

from fantasy_api.best_ball.lineup_sim import PlayoffSamples

WILD_CARD = 0
DIVISIONAL = 1


@dataclass(frozen=True)
class SecondBye:
    team: str  # the roster's team likeliest to have the bye alongside his
    odds: float  # odds his team and any of the roster's other teams both have it


def second_byes(
    samples: PlayoffSamples | None, roster_teams: Iterable[str], marked: Collection[str]
) -> dict[str, SecondBye]:
    """Each team's odds of sharing the bye week with the roster's teams; teams that never do
    are left out. Two teams marked as expected byes are sure to, whatever the samples say."""
    roster = sorted(set(roster_teams))
    found: dict[str, SecondBye] = {}
    if samples is not None:
        index = {team: i for i, team in enumerate(samples.teams)}
        bye = samples.plays[:, DIVISIONAL] & ~samples.plays[:, WILD_CARD]
        held = [team for team in roster if team in index]
        for team, column in index.items():
            others = [index[other] for other in held if other != team]
            if not others:
                continue
            both = bye[:, [column]] & bye[:, others]
            odds = float(both.any(axis=1).mean())
            if odds > 0:
                likeliest = others[int(both.mean(axis=0).argmax())]
                found[team] = SecondBye(samples.teams[likeliest], odds)
    for team in marked:
        for other in roster:
            if other != team and other in marked:
                found[team] = SecondBye(other, 1.0)
                break
    return found


def second_bye_discount(second_bye: SecondBye | None, factor: float) -> float:
    """What a score is multiplied by: the factor if both teams are sure to have the bye."""
    return 1 - second_bye.odds * (1 - factor) if second_bye else 1.0
