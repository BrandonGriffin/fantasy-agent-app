"""Each player's fantasy points per game this season, scored for each site.

Sleeper's own point totals use its scoring, so games are re-scored from the raw stats with
each site's rules. DraftKings (from its rules page) is full PPR with 3-point bonuses at 300
passing, 100 rushing and 100 receiving yards, and 6 for a return touchdown (Sleeper's st_td,
which covers punt, kickoff and field goal returns) or an offensive fumble recovery
touchdown (fum_rec_td). Underdog is, as best we know, half PPR with -2 for a lost fumble
and no bonuses or return touchdowns.

A season's games don't count equally: each game's weight halves every HALF_LIFE_WEEKS weeks
before the latest week with stats, so a new role, a trade or a slump shows up sooner, and a
player who hasn't played in a while leans on his ADP guess.

Usage is a second opinion on recent form. A player's share of his team's opportunities
(targets for receivers, carries and targets for backs, snaps for quarterbacks) over his
last RECENT_GAMES games, over his share for the season, nudges his mean by USAGE_WEIGHT of
the change, up to USAGE_CAP either way: a receiver whose targets jumped is pulled up before
his points catch up. A few games' share is noisy, so only part of the change counts.

Players on IR or PUP (OUT_FOR_PLAYOFFS) are counted out of the playoffs unless they're
listed as returning; Out, Doubtful and Questionable are left alone, since the playoffs are
weeks away.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

import httpx

from fantasy_api.best_ball.models import Platform
from fantasy_api.cache import RefreshableCache
from fantasy_api.sources import sleeper
from fantasy_api.sources.sleeper import PlayerStatus, SeasonStats, StatLine

HALF_LIFE_WEEKS = 4.0
RECENT_GAMES = 4
USAGE_WEIGHT = 0.5
USAGE_CAP = 0.15
OUT_FOR_PLAYOFFS = frozenset({"IR", "PUP"})

_SHARED = {
    "pass_yd": 0.04,
    "pass_td": 4.0,
    "pass_int": -1.0,
    "rush_yd": 0.1,
    "rush_td": 6.0,
    "rec_yd": 0.1,
    "rec_td": 6.0,
    "pass_2pt": 2.0,
    "rush_2pt": 2.0,
    "rec_2pt": 2.0,
}
SCORING: Mapping[Platform, Mapping[str, float]] = {
    Platform.DRAFTKINGS: _SHARED | {"rec": 1.0, "fum_lost": -1.0, "st_td": 6.0, "fum_rec_td": 6.0},
    Platform.UNDERDOG: _SHARED | {"rec": 0.5, "fum_lost": -2.0},
}
BONUSES: Mapping[Platform, Mapping[str, tuple[float, float]]] = {
    Platform.DRAFTKINGS: {"pass_yd": (300, 3.0), "rush_yd": (100, 3.0), "rec_yd": (100, 3.0)},
    Platform.UNDERDOG: {},
}


@dataclass(frozen=True)
class Opportunities:
    label: str  # what the share is of, e.g. "targets"
    stats: tuple[str, ...]  # Sleeper stats that count; summed over his team for the total
    team_stat: str | None = None  # a per-row team total to use instead of summing


OPPORTUNITIES: Mapping[str, Opportunities] = {
    "QB": Opportunities("snaps", ("off_snp",), team_stat="tm_off_snp"),
    "RB": Opportunities("carries and targets", ("rush_att", "rec_tgt")),
    "WR": Opportunities("targets", ("rec_tgt",)),
    "TE": Opportunities("targets", ("rec_tgt",)),
}


@dataclass(frozen=True)
class RecentForm:
    games: int  # his last RECENT_GAMES games, or fewer
    mean: float  # points per game in them
    share: float | None  # his share of his team's opportunities in them; None if unknown
    share_of: str  # what the share is of
    usage: float  # what his mean was multiplied by, from recent share over season share


@dataclass(frozen=True)
class PlayerForm:
    team: str
    games: int
    weight: float  # the games after recency weighting, each counting 1 at the latest week
    mean: float  # points per game, recency-weighted and nudged by usage
    variance: float  # recency-weighted variance of the weekly points, scaled with the mean
    recent: RecentForm


def season_stats_cache(
    *, new_client: Callable[[], httpx.AsyncClient] = sleeper.sleeper_client
) -> RefreshableCache[SeasonStats]:
    async def load() -> SeasonStats:
        async with new_client() as client:
            return await sleeper.fetch_season(client)

    return RefreshableCache(load)


def score(platform: Platform, stats: Mapping[str, float]) -> float:
    points = sum(stats.get(stat, 0.0) * value for stat, value in SCORING[platform].items())
    for stat, (threshold, bonus) in BONUSES[platform].items():
        if stats.get(stat, 0.0) >= threshold:
            points += bonus
    return points


def season_form(
    platform: Platform,
    lines: Iterable[StatLine],
    key: Callable[[str], str],
    through_week: int | None = None,
) -> dict[str, list[PlayerForm]]:
    """Each player's form, keyed by key(name); players who share a key are all listed.

    Games are weighted back from through_week, or the latest week in the lines.
    """
    lines = list(lines)
    latest = (
        through_week if through_week is not None else max((line.week for line in lines), default=0)
    )
    totals = _team_totals(lines)
    games: defaultdict[tuple[str, str, str], list[StatLine]] = defaultdict(list)
    for line in lines:
        games[key(line.name), line.position, line.team].append(line)

    forms: defaultdict[str, list[PlayerForm]] = defaultdict(list)
    for (name, position, team), played in games.items():
        played.sort(key=lambda line: line.week)
        points = [score(platform, line.stats) for line in played]
        weights = [0.5 ** ((latest - line.week) / HALF_LIFE_WEEKS) for line in played]
        weight = sum(weights)
        mean = sum(w * p for w, p in zip(weights, points, strict=True)) / weight
        variance = sum(w * (p - mean) ** 2 for w, p in zip(weights, points, strict=True)) / weight
        recent = _recent(position, played, points, totals)
        forms[name].append(
            PlayerForm(
                team=team,
                games=len(points),
                weight=weight,
                mean=mean * recent.usage,
                variance=variance * recent.usage**2,
                recent=recent,
            )
        )
    return dict(forms)


def _team_totals(lines: Iterable[StatLine]) -> dict[tuple[int, str], Counter[str]]:
    """Each team's stat totals for each week, from the players who played."""
    totals: defaultdict[tuple[int, str], Counter[str]] = defaultdict(Counter)
    for line in lines:
        totals[line.week, line.played_for or line.team].update(line.stats)
    return dict(totals)


def _recent(
    position: str,
    played: list[StatLine],
    points: list[float],
    totals: Mapping[tuple[int, str], Counter[str]],
) -> RecentForm:
    opportunities = OPPORTUNITIES.get(position)
    recent = played[-RECENT_GAMES:]
    mean = sum(points[-RECENT_GAMES:]) / len(recent)
    if opportunities is None:
        return RecentForm(games=len(recent), mean=mean, share=None, share_of="", usage=1.0)
    share = _share(opportunities, recent, totals)
    season = _share(opportunities, played, totals)
    usage = 1.0
    if share is not None and season:
        nudge = USAGE_WEIGHT * (share / season - 1)
        usage = 1 + min(USAGE_CAP, max(-USAGE_CAP, nudge))
    return RecentForm(
        games=len(recent), mean=mean, share=share, share_of=opportunities.label, usage=usage
    )


def _share(
    opportunities: Opportunities,
    lines: Iterable[StatLine],
    totals: Mapping[tuple[int, str], Counter[str]],
) -> float | None:
    """His opportunities over his team's, pooled over the games."""
    his = 0.0
    team = 0.0
    for line in lines:
        his += sum(line.stats.get(stat, 0.0) for stat in opportunities.stats)
        if opportunities.team_stat is not None:
            team += line.stats.get(opportunities.team_stat, 0.0)
        else:
            week = totals.get((line.week, line.played_for or line.team), Counter())
            team += sum(week[stat] for stat in opportunities.stats)
    return his / team if team > 0 else None


def form_for(forms: Mapping[str, list[PlayerForm]], key: str, team: str) -> PlayerForm | None:
    """The form for the player with this key, preferring one on his sheet team."""
    found = forms.get(key, [])
    on_team = [form for form in found if form.team == team]
    return max(on_team or found, key=lambda form: form.games, default=None)


def injury_statuses(
    statuses: Iterable[PlayerStatus], key: Callable[[str], str]
) -> dict[str, list[PlayerStatus]]:
    """Each player's injury status, keyed by key(name)."""
    by_key: defaultdict[str, list[PlayerStatus]] = defaultdict(list)
    for status in statuses:
        by_key[key(status.name)].append(status)
    return dict(by_key)


def status_for(statuses: Mapping[str, list[PlayerStatus]], key: str, team: str) -> str | None:
    """The status for the player with this key on his sheet team, or for the only player
    with this key; None when it's unclear which player is meant."""
    found = statuses.get(key, [])
    on_team = [status for status in found if status.team == team]
    if on_team:
        return on_team[0].injury_status
    return found[0].injury_status if len(found) == 1 else None
