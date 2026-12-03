"""How much your other drafts already lean on each Super Bowl.

A round-by-round playoff contest is decided in Super Bowl week, when a roster scores only
from its players in that one game. A roster is live in a Super Bowl with LIVE_PLAYERS or
more players on its two teams, half a DraftKings lineup. A team's overlap is the share of
your other rosters live in the Super Bowls it reaches, weighted by each matchup's odds:
high overlap means another player from that team adds to an outcome your drafts already
depend on instead of covering one they don't.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

LIVE_PLAYERS = 3
MATCHUPS_SHOWN = 8

type Matchup = tuple[str, str]  # (AFC team, NFC team)


@dataclass(frozen=True)
class SuperBowlExposure:
    afc: str
    nfc: str
    odds: float
    rosters: int  # your other rosters live in this Super Bowl


def live_rosters(rosters: Sequence[Sequence[str]], matchup: Matchup) -> int:
    """How many rosters, each given as its players' NFL teams, are live in the matchup."""
    afc, nfc = matchup
    return sum(teams[afc] + teams[nfc] >= LIVE_PLAYERS for teams in (Counter(r) for r in rosters))


def overlaps(
    rosters: Sequence[Sequence[str]], super_bowls: Mapping[Matchup, float]
) -> dict[str, float]:
    """Each team's odds-weighted share of the rosters live in the Super Bowls it reaches;
    none without rosters, and teams with no chance to reach one are left out."""
    if not rosters:
        return {}
    reach: defaultdict[str, float] = defaultdict(float)
    shared: defaultdict[str, float] = defaultdict(float)
    for matchup, odds in super_bowls.items():
        live = live_rosters(rosters, matchup) / len(rosters)
        for team in matchup:
            reach[team] += odds
            shared[team] += odds * live
    return {team: shared[team] / odds for team, odds in reach.items() if odds > 0}


def exposure(
    rosters: Sequence[Sequence[str]],
    super_bowls: Mapping[Matchup, float],
    limit: int = MATCHUPS_SHOWN,
) -> list[SuperBowlExposure]:
    """The likeliest Super Bowls and how many of the rosters are live in each."""
    likeliest = sorted(super_bowls.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [
        SuperBowlExposure(afc, nfc, odds, live_rosters(rosters, (afc, nfc)))
        for (afc, nfc), odds in likeliest
        if odds > 0
    ]


def overlap_discount(overlap: float | None, factor: float) -> float:
    """What a score is multiplied by: the factor when every other roster is live in his
    team's Super Bowls, 1 when none are."""
    if overlap is None:
        return 1.0
    return 1 - overlap * (1 - factor)
