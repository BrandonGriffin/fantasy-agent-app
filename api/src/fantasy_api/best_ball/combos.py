"""Super Bowl combo coverage for playoff best-ball rosters.

A combo is an ordered (main, secondary) pair of teams from opposite conferences. The main
team is the team of a quarterback on the roster, so a roster with two quarterbacks can have
two main teams. A pair counts when the roster's players from just those two teams can fill
the platform's whole starting lineup, i.e. the roster still fields a full team if those two
teams meet in the Super Bowl. A combo is ideal when the roster also has the secondary
team's quarterback.
"""

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from fantasy_api import normalize
from fantasy_api.best_ball.models import DraftedTeam, Platform
from fantasy_api.sources.google_sheet import PlayerInfo

AFC = frozenset(
    {
        "BAL",
        "BUF",
        "CIN",
        "CLE",
        "DEN",
        "HOU",
        "IND",
        "JAX",
        "KC",
        "LAC",
        "LV",
        "MIA",
        "NE",
        "NYJ",
        "PIT",
        "TEN",
    }
)
NFC = frozenset(
    {
        "ARI",
        "ATL",
        "CAR",
        "CHI",
        "DAL",
        "DET",
        "GB",
        "LAR",
        "MIN",
        "NO",
        "NYG",
        "PHI",
        "SEA",
        "SF",
        "TB",
        "WAS",
    }
)

RECEIVER = "W/T"  # Underdog's label for a wide receiver or tight end
_FLEX = frozenset({"RB", "WR", "TE", RECEIVER})

# Starting lineup slots, each the set of positions that can fill it.
LINEUPS: Mapping[Platform, tuple[frozenset[str], ...]] = {
    Platform.DRAFTKINGS: (
        frozenset({"QB"}),
        frozenset({"RB"}),
        frozenset({"WR", RECEIVER}),
        frozenset({"WR", RECEIVER}),
        frozenset({"TE", RECEIVER}),
        _FLEX,
    ),
    Platform.UNDERDOG: (
        frozenset({"QB"}),
        frozenset({"RB"}),
        frozenset({"WR", "TE", RECEIVER}),
        frozenset({"WR", "TE", RECEIVER}),
        _FLEX,
    ),
}


@dataclass(frozen=True)
class Pair:
    main: str
    secondary: str


@dataclass(frozen=True)
class Combo:
    main: str
    secondary: str
    ideal: bool


@dataclass(frozen=True)
class RosterCombos:
    league_id: str
    combos: list[Combo]


@dataclass(frozen=True)
class ComboCount:
    main: str
    secondary: str
    rosters: int  # rosters with this combo
    ideal: int  # of those, rosters that also have the secondary team's quarterback


@dataclass(frozen=True)
class ComboCoverage:
    rosters: list[RosterCombos]
    counts: list[ComboCount]  # sorted by (main, secondary); pairs no roster has are left out
    gaps: list[Pair]  # sorted; opposite-conference pairs of non-excluded teams no roster has


def roster_combos(
    team: DraftedTeam,
    players: Mapping[str, PlayerInfo],
    excluded: Collection[str] = frozenset(),
    key: Callable[[str], str] = normalize.player_name,
) -> list[Combo]:
    """Every combo the roster covers, sorted by (main, secondary).

    `key` turns a pick's name into its key in `players`.
    """
    check_teams(excluded)
    slots = lineup(team.platform)
    positions = positions_by_team(rostered_players(team, players, key))
    quarterbacks = {nfl_team for nfl_team, held in positions.items() if held["QB"]}

    combos = []
    for main in sorted(quarterbacks - set(excluded)):
        for secondary in sorted(opponents(main) - set(excluded)):
            if unfilled_slots(slots, pair_positions(positions, main, secondary)) == 0:
                combos.append(
                    Combo(main=main, secondary=secondary, ideal=secondary in quarterbacks)
                )
    return combos


def combo_coverage(
    teams: Iterable[DraftedTeam],
    players: Mapping[Platform, Mapping[str, PlayerInfo]],
    excluded: Collection[str] = frozenset(),
    key: Callable[[str], str] = normalize.player_name,
) -> ComboCoverage:
    """Coverage across rosters, reading each roster's picks with its own platform's players."""
    rosters = [
        RosterCombos(
            league_id=team.league_id,
            combos=roster_combos(team, players.get(team.platform, {}), excluded, key),
        )
        for team in teams
    ]
    held: Counter[tuple[str, str]] = Counter()
    ideal: Counter[tuple[str, str]] = Counter()
    for roster in rosters:
        for combo in roster.combos:
            pair = (combo.main, combo.secondary)
            held[pair] += 1
            ideal[pair] += combo.ideal
    counts = [
        ComboCount(
            main=main,
            secondary=secondary,
            rosters=held[main, secondary],
            ideal=ideal[main, secondary],
        )
        for main, secondary in sorted(held)
    ]
    gaps = [
        Pair(main=main, secondary=secondary)
        for main in sorted((AFC | NFC) - set(excluded))
        for secondary in sorted(opponents(main) - set(excluded))
        if (main, secondary) not in held
    ]
    return ComboCoverage(rosters=rosters, counts=counts, gaps=gaps)


def check_teams(teams: Collection[str]) -> None:
    """Raise ValueError naming any team that isn't one of the 32 abbreviations."""
    unknown = set(teams) - AFC - NFC
    if unknown:
        raise ValueError(f"unknown teams: {', '.join(sorted(unknown))}")


def lineup(platform: Platform) -> tuple[frozenset[str], ...]:
    try:
        return LINEUPS[platform]
    except KeyError:
        raise ValueError(f"no playoff lineup for {platform}") from None


def opponents(team: str) -> frozenset[str]:
    return NFC if team in AFC else AFC


def rostered_players(
    team: DraftedTeam,
    players: Mapping[str, PlayerInfo],
    key: Callable[[str], str] = normalize.player_name,
) -> list[PlayerInfo]:
    """The team's picks found on the ADP tab; picks without an ADP row are left out."""
    found = (players.get(key(pick.name)) for pick in team.picks)
    return [info for info in found if info is not None]


def positions_by_team(players: Iterable[PlayerInfo]) -> dict[str, Counter[str]]:
    """{NFL team: Counter of positions}, for all 32 teams; players on no team are left out."""
    positions: dict[str, Counter[str]] = {nfl_team: Counter() for nfl_team in AFC | NFC}
    for info in players:
        if info.nfl_team in positions:
            positions[info.nfl_team][info.position] += 1
    return positions


def pair_positions(
    positions: Mapping[str, Counter[str]], main: str, secondary: str
) -> Counter[str]:
    """Positions that can start for a (main, secondary) combo.

    The secondary team's quarterbacks are left out: the combo's QB is the main team's, and a
    secondary QB in the QB slot would make it the reverse combo.
    """
    available = positions[main] + positions[secondary]
    available["QB"] -= positions[secondary]["QB"]
    return available


def unfilled_slots(slots: Sequence[frozenset[str]], available: Counter[str]) -> int:
    """The fewest slots left empty when filling the lineup from the available positions.

    Backtracks over which position fills each slot, and over leaving it empty, so a flex
    slot never uses up a player a later slot needed. Lineups are at most 6 slots.
    """
    if not slots:
        return 0
    first, *rest = slots
    fewest = 1 + unfilled_slots(rest, available)
    for position in first:
        if fewest == 0:
            break
        if available[position] > 0:
            available[position] -= 1
            fewest = min(fewest, unfilled_slots(rest, available))
            available[position] += 1
    return fewest
