"""How safely each Super Bowl combo is held: the chance at least one roster with it advances.

A roster's chance is its pod win chance as saved once its last pick was in (see the draft
history), or an even share of its pod (advancing spots over pod size) when none was saved.
A combo's coverage is 1 - the product of (1 - chance) over the rosters that have it: two
30% rosters cover it 51%. Rosters are treated as independent, so shared players make
coverage read a little high.

A combo is thin by how much of it is still open, 1 - coverage, times its Super Bowl odds
relative to the average possible matchup when odds are known, so the thinnest combos are the
likely matchups the portfolio is least sure to still hold after Wild Card week.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from math import prod

from fantasy_api.best_ball.combos import AFC, NFC, RosterCombos, opponents
from fantasy_api.best_ball.models import DraftedTeam, Platform

POD_SIZE = 6


@dataclass(frozen=True)
class ComboHealth:
    main: str
    secondary: str
    rosters: int  # rosters with this combo
    best: float | None  # the best chance among them; None when no roster has it
    coverage: float  # chance at least one of them advances
    super_bowl_odds: float | None  # odds the two teams meet; None when odds are unavailable
    thin: float  # 1 - coverage, weighted by the matchup's odds relative to the average


def coverage(chances: Iterable[float]) -> float:
    return 1 - prod(1 - chance for chance in chances)


def even_share(team: DraftedTeam, boards: Mapping[str, tuple[int, int]]) -> float:
    """advancing / pod size, from the pasted Underdog board when there is one."""
    if team.platform == Platform.UNDERDOG and team.league_id in boards:
        teams, advancing = boards[team.league_id]
        return advancing / teams
    return 1 / POD_SIZE


def roster_chances(
    teams: Iterable[DraftedTeam],
    saved: Mapping[str, float],
    boards: Mapping[str, tuple[int, int]],
) -> dict[str, float]:
    """{league ID: chance to advance from its pod}, saved or an even share."""
    return {team.league_id: saved.get(team.league_id, even_share(team, boards)) for team in teams}


def pair_coverage(
    rosters: Iterable[RosterCombos], chances: Mapping[str, float]
) -> dict[tuple[str, str], float]:
    """{(main, secondary): coverage} for every combo some roster has."""
    held = _held(rosters, chances)
    return {pair: coverage(found) for pair, found in held.items()}


def combo_health(
    rosters: Iterable[RosterCombos],
    chances: Mapping[str, float],
    excluded: Collection[str] = frozenset(),
    super_bowl_odds: Mapping[tuple[str, str], float] | None = None,
) -> list[ComboHealth]:
    """Every combo of non-excluded teams, thinnest first."""
    held = _held(rosters, chances)
    playable = (AFC | NFC) - set(excluded)
    pairs = [
        (main, secondary)
        for main in sorted(playable)
        for secondary in sorted(opponents(main) & playable)
    ]
    weights = _relative_odds(super_bowl_odds, playable) if super_bowl_odds else {}
    health = []
    for main, secondary in pairs:
        found = held.get((main, secondary), [])
        covered = coverage(found)
        matchup = _matchup(main, secondary)
        health.append(
            ComboHealth(
                main=main,
                secondary=secondary,
                rosters=len(found),
                best=max(found) if found else None,
                coverage=covered,
                super_bowl_odds=super_bowl_odds.get(matchup, 0.0) if super_bowl_odds else None,
                thin=(1 - covered) * weights.get(matchup, 1.0),
            )
        )
    health.sort(key=lambda combo: (-combo.thin, combo.main, combo.secondary))
    return health


def _held(
    rosters: Iterable[RosterCombos], chances: Mapping[str, float]
) -> dict[tuple[str, str], list[float]]:
    held: dict[tuple[str, str], list[float]] = defaultdict(list)
    for roster in rosters:
        chance = chances.get(roster.league_id, 1 / POD_SIZE)
        for combo in roster.combos:
            held[combo.main, combo.secondary].append(chance)
    return held


def _matchup(main: str, secondary: str) -> tuple[str, str]:
    return (main, secondary) if main in AFC else (secondary, main)


def _relative_odds(
    odds: Mapping[tuple[str, str], float], playable: Collection[str]
) -> dict[tuple[str, str], float]:
    possible = [(afc, nfc) for afc in AFC & set(playable) for nfc in NFC & set(playable)]
    mean = sum(odds.get(pair, 0.0) for pair in possible) / len(possible) if possible else 0.0
    if mean == 0:
        return {}
    return {pair: odds.get(pair, 0.0) / mean for pair in possible}
