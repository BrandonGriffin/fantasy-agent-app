"""Playoff rounds as they're played: each round's games, how much of each is left, and the
players' stats so far.

ESPN has the games and clocks and Sleeper has the stats, so nothing here calls DraftKings or
Underdog. Points are scored with each site's rules (player_stats), and a stat correction can
put them briefly out of step with the site.

A player's round is his points so far and the share of his game left. A player whose team
isn't playing has none left. Neither does one Sleeper lists in OUT_THIS_ROUND, nor one with no
stats by NO_SHOW of his game, who is either inactive or not being used.
"""

import asyncio
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date

import httpx

from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.player_stats import OUT_FOR_PLAYOFFS, injury_statuses, score, status_for
from fantasy_api.best_ball.seeding import LiveGame
from fantasy_api.cache import RefreshableCache
from fantasy_api.sources import espn, sleeper
from fantasy_api.sources.google_sheet import PlayerInfo
from fantasy_api.sources.sleeper import PlayerStatus, StatLine

ROUND_NAMES = {1: "Wild Card", 2: "Divisional", 3: "Conference", 4: "Super Bowl"}
ROUND_GAMES = {1: 6, 2: 4, 3: 2, 4: 1}
OUT_THIS_ROUND = OUT_FOR_PLAYOFFS | {"Out", "Doubtful", "Sus"}
NO_SHOW = 0.5


@dataclass(frozen=True)
class PlayoffRound:
    number: int  # 1 for the Wild Card round to 4 for the Super Bowl
    games: list[LiveGame]  # those with both teams known
    lines: list[StatLine] = field(default_factory=list)
    statuses: list[PlayerStatus] = field(default_factory=list)

    @property
    def started(self) -> bool:
        return any(game.left < 1 for game in self.games)

    @property
    def set(self) -> bool:
        """Every game's teams are known."""
        return len(self.games) == ROUND_GAMES[self.number]

    @property
    def finished(self) -> bool:
        return self.set and not any(game.left > 0 for game in self.games)


@dataclass(frozen=True)
class PlayerRound:
    points: float  # scored so far
    left: float  # share of his game he still has to play; 0 when he's done or not playing


async def fetch_rounds(
    espn_client: httpx.AsyncClient, sleeper_client: httpx.AsyncClient, season: int
) -> dict[int, PlayoffRound]:
    """Every playoff round with a game set, by number, with stats for those under way."""
    games = await espn.fetch_playoff_games(espn_client, season)
    rounds = {
        number: PlayoffRound(number, [game for game in games if game.game.week == number])
        for number in sorted({game.game.week for game in games})
    }
    under_way = [number for number, played in rounds.items() if played.started]
    stats = await asyncio.gather(
        *(sleeper.fetch_playoff_round(sleeper_client, season, number) for number in under_way)
    )
    for number, (lines, statuses) in zip(under_way, stats, strict=True):
        rounds[number] = PlayoffRound(number, rounds[number].games, lines, statuses)
    return rounds


def playoff_rounds_cache(
    *,
    today: Callable[[], date] = date.today,
    new_espn: Callable[[], httpx.AsyncClient] = espn.espn_client,
    new_sleeper: Callable[[], httpx.AsyncClient] = sleeper.sleeper_client,
) -> RefreshableCache[dict[int, PlayoffRound]]:
    async def load() -> dict[int, PlayoffRound]:
        async with new_espn() as espn_client, new_sleeper() as sleeper_client:
            return await fetch_rounds(espn_client, sleeper_client, espn.season_for(today()))

    return RefreshableCache(load)


def player_rounds(
    platform: Platform,
    played: PlayoffRound,
    key: Callable[[str], str],
    earlier_statuses: Mapping[str, list[PlayerStatus]] | None = None,
) -> Callable[[PlayerInfo], PlayerRound]:
    """Looks up a player's round. Sleeper's statuses from the round itself come first, then
    the earlier ones until his game starts, since Sleeper only lists players who have played."""
    left = {team: game.left for game in played.games for team in (game.game.home, game.game.away)}
    lines: defaultdict[str, list[StatLine]] = defaultdict(list)
    for line in played.lines:
        lines[key(line.name)].append(line)
    statuses = injury_statuses(played.statuses, key)

    def look_up(info: PlayerInfo) -> PlayerRound:
        name = key(info.name)
        found = lines.get(name, [])
        on_team = [line for line in found if line.team == info.nfl_team]
        line = on_team[0] if on_team else found[0] if len(found) == 1 else None
        points = score(platform, line.stats) if line is not None else 0.0
        to_play = left.get(info.nfl_team, 0.0)
        status = status_for(statuses, name, info.nfl_team)
        if status is None and to_play == 1:
            status = status_for(earlier_statuses or {}, name, info.nfl_team)
        if status in OUT_THIS_ROUND or (line is None and to_play <= NO_SHOW):
            to_play = 0.0
        return PlayerRound(points, to_play)

    return look_up
