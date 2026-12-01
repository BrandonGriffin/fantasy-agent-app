"""Each player's fantasy points per game this season, scored for each site.

Sleeper's own point totals use its scoring, so games are re-scored from the raw stats with
each site's rules. DraftKings (from its rules page) is full PPR with 3-point bonuses at 300
passing, 100 rushing and 100 receiving yards, and 6 for a return touchdown (Sleeper's st_td,
which covers punt, kickoff and field goal returns) or an offensive fumble recovery
touchdown (fum_rec_td). Underdog is, as best we know, half PPR with -2 for a lost fumble
and no bonuses or return touchdowns.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

import httpx

from fantasy_api.best_ball.models import Platform
from fantasy_api.cache import RefreshableCache
from fantasy_api.sources import sleeper
from fantasy_api.sources.sleeper import SeasonStats, StatLine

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
class PlayerForm:
    team: str
    games: int
    mean: float  # points per game
    variance: float  # population variance of the weekly points
    injury_status: str | None  # Sleeper's, from his latest game's row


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
    platform: Platform, lines: Iterable[StatLine], key: Callable[[str], str]
) -> dict[str, list[PlayerForm]]:
    """Each player's form, keyed by key(name); players who share a key are all listed."""
    games: defaultdict[tuple[str, str, str], list[StatLine]] = defaultdict(list)
    for line in lines:
        games[key(line.name), line.position, line.team].append(line)

    forms: defaultdict[str, list[PlayerForm]] = defaultdict(list)
    for (name, _, team), played in games.items():
        points = [score(platform, line.stats) for line in played]
        mean = sum(points) / len(points)
        latest = max(played, key=lambda line: line.week)
        forms[name].append(
            PlayerForm(
                team=team,
                games=len(points),
                mean=mean,
                variance=sum((p - mean) ** 2 for p in points) / len(points),
                injury_status=latest.injury_status,
            )
        )
    return dict(forms)


def form_for(forms: Mapping[str, list[PlayerForm]], key: str, team: str) -> PlayerForm | None:
    """The form for the player with this key, preferring one on his sheet team."""
    found = forms.get(key, [])
    on_team = [form for form in found if form.team == team]
    return max(on_team or found, key=lambda form: form.games, default=None)
