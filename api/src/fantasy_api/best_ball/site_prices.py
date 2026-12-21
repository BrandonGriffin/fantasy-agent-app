"""Where each player and each team's players are cheaper: DraftKings or Underdog.

The two drafts are different lengths (6 teams of 12 rounds against 6 of 10), so an ADP is
read as its share of the draft. Some of the gap between the sites isn't a mispricing: a
DraftKings TE slot, full PPR and yardage bonuses against Underdog's W/T flex and half PPR
move whole positions, and the two fields can draft deeper or shallower overall. So a
player's edge is his gap less the median gap at his position: what's left is how much
cheaper he is on Underdog than players like him (negative: cheaper on DraftKings).

An ADP in a draft's last round is capped: the player is often not drafted at all, so his
real price could be anything later, and on a team out of the playoff picture it says
nothing. Capped players are listed and flagged but left out of the position medians and
team edges.

A team's edge is the mean of its uncapped players' edges. Your exposure is the share of your
rosters on each site with the player, and a team's the players from it per roster.
"""

import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from fantasy_api.best_ball.models import DraftedTeam, Platform
from fantasy_api.best_ball.pod import POD_SIZE
from fantasy_api.sources.google_sheet import PlayerInfo

POSITIONS = ("QB", "RB", "WR", "TE")
MIN_POSITION_PLAYERS = 3  # fewer than this at a position, and the median of all is used


@dataclass(frozen=True)
class PlayerPrice:
    name: str
    position: str
    nfl_team: str
    dk_adp: float
    ud_adp: float
    dk_share: float  # the ADP's share of the draft, 0 to 1
    ud_share: float
    edge: float  # how much later he goes on Underdog than his position does, as a share
    dk_exposure: float  # your DraftKings rosters with him, 0 to 1
    ud_exposure: float
    capped: bool  # his ADP is in the last round on a site, so his gap isn't a fair price


@dataclass(frozen=True)
class TeamPrice:
    nfl_team: str
    players: int  # uncapped, with an ADP on both sites
    edge: float
    dk_per_roster: float  # the team's players on your average DraftKings roster
    ud_per_roster: float


@dataclass(frozen=True)
class SitePrices:
    players: list[PlayerPrice]  # biggest edge first: cheapest on Underdog at the top
    teams: list[TeamPrice]
    position_gaps: dict[str, float]  # each position's median gap, Underdog less DraftKings
    dk_rosters: int
    ud_rosters: int


def site_prices(
    draftkings: Mapping[str, PlayerInfo],
    underdog: Mapping[str, PlayerInfo],
    rosters: Iterable[DraftedTeam],
    key: Callable[[str], str],
    *,
    dk_picks: int,
    ud_picks: int,
) -> SitePrices:
    """Every player with an ADP on both sites, priced against his position; the ADP tabs
    are keyed by key(name), and dk_picks and ud_picks are each draft's length."""
    both = [
        (dk, ud)
        for name, dk in draftkings.items()
        if dk.adp and (ud := underdog.get(name)) is not None and ud.adp
    ]

    def capped(dk: PlayerInfo, ud: PlayerInfo) -> bool:
        return _last_round(dk, dk_picks) or _last_round(ud, ud_picks)

    gaps: dict[str, list[float]] = defaultdict(list)
    for dk, ud in both:
        if not capped(dk, ud):
            gaps[_position(dk, ud)].append(_share(ud, ud_picks) - _share(dk, dk_picks))
    every = [gap for position in gaps.values() for gap in position]
    overall = statistics.median(every) if every else 0.0
    medians: dict[str, float] = defaultdict(
        lambda: overall,
        {
            position: statistics.median(values)
            for position, values in gaps.items()
            if len(values) >= MIN_POSITION_PLAYERS
        },
    )

    mine = _rosters(rosters, key)
    counts = {
        platform: Counter(name for roster in held for name in roster)
        for platform, held in mine.items()
    }
    sizes = {platform: len(held) for platform, held in mine.items()}

    def exposure(platform: Platform, name: str) -> float:
        return counts[platform][key(name)] / sizes[platform] if sizes[platform] else 0.0

    players = sorted(
        (
            PlayerPrice(
                name=dk.name,
                position=_position(dk, ud),
                nfl_team=dk.nfl_team,
                dk_adp=dk.adp or 0.0,
                ud_adp=ud.adp or 0.0,
                dk_share=_share(dk, dk_picks),
                ud_share=_share(ud, ud_picks),
                edge=_share(ud, ud_picks) - _share(dk, dk_picks) - medians[_position(dk, ud)],
                dk_exposure=exposure(Platform.DRAFTKINGS, dk.name),
                ud_exposure=exposure(Platform.UNDERDOG, dk.name),
                capped=capped(dk, ud),
            )
            for dk, ud in both
        ),
        key=lambda price: price.edge,
        reverse=True,
    )

    by_team: dict[str, list[float]] = defaultdict(list)
    for price in players:
        if not price.capped:
            by_team[price.nfl_team].append(price.edge)
    teams_of = {
        platform: _team_counts(held, draftkings, underdog) for platform, held in mine.items()
    }

    def per_roster(platform: Platform, team: str) -> float:
        return teams_of[platform][team] / sizes[platform] if sizes[platform] else 0.0

    teams = sorted(
        (
            TeamPrice(
                nfl_team=team,
                players=len(edges),
                edge=statistics.fmean(edges),
                dk_per_roster=per_roster(Platform.DRAFTKINGS, team),
                ud_per_roster=per_roster(Platform.UNDERDOG, team),
            )
            for team, edges in by_team.items()
        ),
        key=lambda price: price.edge,
        reverse=True,
    )
    return SitePrices(
        players=players,
        teams=teams,
        position_gaps={position: medians[position] for position in sorted(gaps)},
        dk_rosters=sizes[Platform.DRAFTKINGS],
        ud_rosters=sizes[Platform.UNDERDOG],
    )


def _share(info: PlayerInfo, picks: int) -> float:
    return (info.adp or 0.0) / picks


def _last_round(info: PlayerInfo, picks: int) -> bool:
    return (info.adp or 0.0) > picks - POD_SIZE


def _position(dk: PlayerInfo, ud: PlayerInfo) -> str:
    """DraftKings' position, which tells WR from TE; Underdog's when DraftKings has none."""
    return dk.position if dk.position in POSITIONS else ud.position


def _rosters(
    rosters: Iterable[DraftedTeam], key: Callable[[str], str]
) -> dict[Platform, list[set[str]]]:
    """Each site's rosters with picks, as sets of player keys."""
    held: dict[Platform, list[set[str]]] = {Platform.DRAFTKINGS: [], Platform.UNDERDOG: []}
    for roster in rosters:
        names = {key(pick.name) for pick in roster.picks if pick.name}
        if names and roster.platform in held:
            held[roster.platform].append(names)
    return held


def _team_counts(
    rosters: list[set[str]],
    draftkings: Mapping[str, PlayerInfo],
    underdog: Mapping[str, PlayerInfo],
) -> Counter[str]:
    """Players from each NFL team across the rosters, by the ADP tabs' teams."""
    teams: Counter[str] = Counter()
    for roster in rosters:
        for name in roster:
            info = draftkings.get(name) or underdog.get(name)
            if info is not None and info.nfl_team:
                teams[info.nfl_team] += 1
    return teams
