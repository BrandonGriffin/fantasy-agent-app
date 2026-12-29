"""This season's playoff odds: ESPN's schedule and lines run through the seeding simulator.

Fetching 18 weeks from ESPN and simulating 10,000 seasons takes a few seconds, so the
unadjusted forecast is cached until someone refreshes it. Personal adjustments (points
added to or taken from a team's rating, say for an injured quarterback) are re-simulated
on each request from the cached schedule rather than cached, since any mix of teams and
points is possible.

An adjustment moves a team's Vegas lines by the same points as its rating: the market
already prices in public news, so an adjustment is your disagreement with it.

When every regular-season game is final, the real seeds and playoff games are fetched too.
"""

import asyncio
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict

from fantasy_api.best_ball.combos import AFC
from fantasy_api.best_ball.seeding import Bracket, Game, SeasonOdds, fit_ratings, simulate
from fantasy_api.cache import Cached, RefreshableCache
from fantasy_api.sources import espn

RUNS = 10_000
MAX_ADJUSTMENT = 14.0
PLAYOFF_GAMES = 13
_SEED = 28  # fixed, so the same schedule and lines always give the same odds


@dataclass(frozen=True)
class Forecast:
    season: int
    games: list[Game]
    ratings: dict[str, float]  # fit from scores, before any adjustment
    odds: SeasonOdds
    adjustments: dict[str, float] = field(default_factory=dict)
    bracket: Bracket | None = None  # the real playoff field, once the regular season is over


class TeamOddsRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    team: str
    conference: Literal["AFC", "NFC"]
    rating: float  # points better than an average team on a neutral field
    adjustment: float
    playoffs: float
    division: float
    bye: float
    super_bowl: float
    champion: float


class MatchupOdds(BaseModel):
    model_config = ConfigDict(frozen=True)

    afc: str
    nfc: str
    odds: float


class PlayoffOddsResponse(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    fetched_at: datetime
    season: int
    runs: int
    games_left: int
    adjustments: dict[str, float]
    teams: list[TeamOddsRow]  # AFC then NFC, each by playoff odds
    super_bowls: list[MatchupOdds]  # most likely first


def apply_adjustments(
    games: Sequence[Game], ratings: Mapping[str, float], adjustments: Mapping[str, float]
) -> tuple[list[Game], dict[str, float]]:
    moved_games = [
        game
        if game.spread is None
        else replace(
            game,
            spread=game.spread + adjustments.get(game.home, 0.0) - adjustments.get(game.away, 0.0),
        )
        for game in games
    ]
    moved_ratings = {team: rating + adjustments.get(team, 0.0) for team, rating in ratings.items()}
    return moved_games, moved_ratings


def adjusted_bracket(
    bracket: Bracket | None, ratings: Mapping[str, float], adjustments: Mapping[str, float]
) -> Bracket | None:
    """The bracket with its lines moved like the schedule's."""
    if bracket is None:
        return None
    games, _ = apply_adjustments(bracket.games, ratings, adjustments)
    return replace(bracket, games=tuple(games))


def forecast(
    season: int,
    games: list[Game],
    adjustments: Mapping[str, float] | None = None,
    *,
    bracket: Bracket | None = None,
    runs: int = RUNS,
) -> Forecast:
    adjustments = dict(adjustments or {})
    ratings = fit_ratings(games)
    moved_games, moved_ratings = apply_adjustments(games, ratings, adjustments)
    odds = simulate(
        moved_games,
        runs,
        random.Random(_SEED),
        moved_ratings,
        adjusted_bracket(bracket, ratings, adjustments),
    )
    return Forecast(season, games, ratings, odds, adjustments, bracket)


def odds_response(cached: Cached[Forecast]) -> PlayoffOddsResponse:
    result = cached.value
    games_left = sum(not game.played for game in result.games)
    if result.bracket is not None:
        games_left += PLAYOFF_GAMES - sum(game.played for game in result.bracket.games)
    rows = [
        TeamOddsRow(
            team=team,
            conference="AFC" if team in AFC else "NFC",
            rating=result.ratings[team],
            adjustment=result.adjustments.get(team, 0.0),
            playoffs=odds.playoffs,
            division=odds.division,
            bye=odds.bye,
            super_bowl=odds.super_bowl,
            champion=odds.champion,
        )
        for team, odds in result.odds.teams.items()
    ]
    rows.sort(key=lambda row: (row.conference, -row.playoffs, -row.bye, row.team))
    matchups = [
        MatchupOdds(afc=afc, nfc=nfc, odds=odds)
        for (afc, nfc), odds in result.odds.super_bowls.items()
    ]
    matchups.sort(key=lambda matchup: (-matchup.odds, matchup.afc, matchup.nfc))
    return PlayoffOddsResponse(
        fetched_at=cached.fetched_at,
        season=result.season,
        runs=result.odds.runs,
        games_left=games_left,
        adjustments=result.adjustments,
        teams=rows,
        super_bowls=matchups,
    )


class AdjustedForecasts:
    """Forecasts re-simulated with personal adjustments, kept for the schedule they ran on.

    Re-simulating takes a couple of seconds, and the same adjustments come back on every
    suggestion while drafting, so the last few are kept. A refreshed schedule has a new
    fetched_at, which leaves the old ones unused until they're pushed out.
    """

    def __init__(self, *, size: int = 8) -> None:
        self._size = size
        self._forecasts: dict[tuple[datetime, tuple[tuple[str, float], ...]], Forecast] = {}

    async def get(
        self, base: Cached[Forecast], adjustments: Mapping[str, float]
    ) -> Cached[Forecast]:
        if not adjustments:
            return base
        key = (base.fetched_at, tuple(sorted(adjustments.items())))
        if key not in self._forecasts:
            schedule = base.value
            adjusted = await asyncio.to_thread(
                forecast,
                schedule.season,
                schedule.games,
                adjustments,
                bracket=schedule.bracket,
                runs=schedule.odds.runs,
            )
            if len(self._forecasts) >= self._size:
                del self._forecasts[next(iter(self._forecasts))]
            self._forecasts[key] = adjusted
        return Cached(self._forecasts[key], base.fetched_at)


def playoff_odds_cache(
    *,
    today: Callable[[], date] = date.today,
    new_client: Callable[[], httpx.AsyncClient] = espn.espn_client,
    runs: int = RUNS,
) -> RefreshableCache[Forecast]:
    async def load() -> Forecast:
        season = espn.season_for(today())
        async with new_client() as client:
            games = await espn.fetch_season(client, season)
            over = bool(games) and all(game.played for game in games)
            bracket = await espn.fetch_bracket(client, season) if over else None
        return await asyncio.to_thread(forecast, season, games, bracket=bracket, runs=runs)

    return RefreshableCache(load)
