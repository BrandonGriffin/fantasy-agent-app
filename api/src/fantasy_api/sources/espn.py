"""Fetch the NFL schedule, scores, betting lines and playoff seeds from ESPN's public API.

The scoreboard needs no login. Each week's response lists every game with its status and,
for games in the next week or so, the sportsbook line ESPN shows.

ESPN numbers the playoff weeks 1, 2, 3 and 5: week 4 is the Pro Bowl. Matchups not set yet
are listed with a placeholder team and are left out. The seeds come from the standings, which
apply every tiebreaker.
"""

import asyncio
import json
from datetime import date
from typing import Any

import httpx

from fantasy_api.best_ball.combos import AFC, NFC
from fantasy_api.best_ball.seeding import Bracket, Game, LiveGame

_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
_STANDINGS_URL = "https://site.api.espn.com/apis/v2/sports/football/nfl/standings"
_REGULAR_SEASON = "2"
_POSTSEASON = "3"
_PLAYOFF_WEEKS = {1: 1, 2: 2, 3: 3, 4: 5}  # round -> ESPN's week
_SEEDS = 7
_QUARTERS = 4
_QUARTER_SECONDS = 900
_OVERTIME_LEFT = 0.05  # sudden death can end on any play
_TIMEOUT_SECONDS = 20
REGULAR_SEASON_WEEKS = 18
_TEAM_NAMES = {"WSH": "WAS"}


class EspnError(Exception):
    """ESPN couldn't be reached, or sent something that isn't a scoreboard."""


def espn_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT_SECONDS)


def season_for(today: date) -> int:
    """The season being played on `today`: one that starts in September ends in February."""
    return today.year if today.month >= 3 else today.year - 1


async def fetch_season(
    client: httpx.AsyncClient, season: int, *, max_concurrent: int = 6
) -> list[Game]:
    """Every regular-season game, played or not, in week order."""
    request_slots = asyncio.Semaphore(max_concurrent)

    async def fetch_one(week: int) -> list[Game]:
        async with request_slots:
            return parse_week(await fetch_week(client, season, week))

    try:
        async with asyncio.TaskGroup() as tasks:
            weeks = [
                tasks.create_task(fetch_one(week)) for week in range(1, REGULAR_SEASON_WEEKS + 1)
            ]
    except* EspnError as failed:
        raise failed.exceptions[0] from None
    return [game for week in weeks for game in week.result()]


async def fetch_bracket(client: httpx.AsyncClient, season: int) -> Bracket:
    """The playoff seeds, and every playoff game with both teams known."""
    try:
        async with asyncio.TaskGroup() as tasks:
            standings = tasks.create_task(_get(client, _STANDINGS_URL, {"season": str(season)}))
            playoffs = tasks.create_task(fetch_playoff_games(client, season))
    except* EspnError as failed:
        raise failed.exceptions[0] from None
    afc, nfc = parse_seeds(standings.result())
    games = [live.game for live in playoffs.result()]
    pairs = {frozenset((seeds[i], seeds[_SEEDS - i])) for seeds in (afc, nfc) for i in range(1, 4)}
    if any(game.week == 1 and frozenset((game.home, game.away)) not in pairs for game in games):
        raise EspnError("the Wild Card games don't match the seeds in the standings")
    return Bracket(afc=afc, nfc=nfc, games=tuple(games))


async def fetch_playoff_games(client: httpx.AsyncClient, season: int) -> list[LiveGame]:
    """Every playoff game with both teams known, in round order."""
    try:
        async with asyncio.TaskGroup() as tasks:
            rounds = [
                tasks.create_task(fetch_week(client, season, week, season_type=_POSTSEASON))
                for week in _PLAYOFF_WEEKS.values()
            ]
    except* EspnError as failed:
        raise failed.exceptions[0] from None
    return [
        game
        for number, text in zip(_PLAYOFF_WEEKS, rounds, strict=True)
        for game in parse_playoff_round(number, text.result())
    ]


async def fetch_week(
    client: httpx.AsyncClient, season: int, week: int, *, season_type: str = _REGULAR_SEASON
) -> str:
    params = {"seasontype": season_type, "week": str(week), "dates": str(season)}
    return await _get(client, _SCOREBOARD_URL, params)


async def _get(client: httpx.AsyncClient, url: str, params: dict[str, str]) -> str:
    try:
        response = await client.get(url, params=params)
    except httpx.HTTPError as err:
        raise EspnError(f"could not reach ESPN: {type(err).__name__}") from err
    if not response.is_success:
        what = f"week {params['week']}" if "week" in params else "the standings"
        raise EspnError(f"ESPN returned HTTP {response.status_code} for {what}")
    return response.text


def parse_week(text: str) -> list[Game]:
    try:
        data = json.loads(text)
        week = int(data["week"]["number"])
        return [_parse_game(week, event) for event in data["events"]]
    except (ValueError, TypeError, KeyError) as err:
        raise EspnError(f"response is not an ESPN scoreboard ({type(err).__name__})") from err


def parse_playoff_round(number: int, text: str) -> list[LiveGame]:
    """The round's games with both teams known; each game's week is the round number."""
    try:
        return [
            LiveGame(_parse_game(number, event), _left(event["status"]))
            for event in json.loads(text)["events"]
            if all(
                _abbreviation(side) in AFC | NFC for side in event["competitions"][0]["competitors"]
            )
        ]
    except (ValueError, TypeError, KeyError) as err:
        raise EspnError(f"response is not an ESPN scoreboard ({type(err).__name__})") from err


def _left(status: dict[str, Any]) -> float:
    if status["type"]["completed"]:
        return 0.0
    if status["type"]["state"] != "in":
        return 1.0
    period = int(status["period"])
    if period > _QUARTERS:
        return _OVERTIME_LEFT
    seconds = (_QUARTERS - period) * _QUARTER_SECONDS + float(status["clock"])
    return seconds / (_QUARTERS * _QUARTER_SECONDS)


def parse_seeds(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The AFC's and NFC's playoff teams, 1 seed first."""
    try:
        by_conference = {}
        for conference in json.loads(text)["children"]:
            seeds = {
                int(stat["value"]): _team(entry)
                for entry in conference["standings"]["entries"]
                for stat in entry["stats"]
                if stat["name"] == "playoffSeed"
            }
            by_conference[conference["abbreviation"]] = tuple(
                seeds[seed] for seed in range(1, _SEEDS + 1)
            )
        return by_conference["AFC"], by_conference["NFC"]
    except (ValueError, TypeError, KeyError) as err:
        raise EspnError(f"response is not ESPN's standings ({type(err).__name__})") from err


def _parse_game(week: int, event: dict[str, Any]) -> Game:
    competition = event["competitions"][0]
    sides = {side["homeAway"]: side for side in competition["competitors"]}
    home, away = sides["home"], sides["away"]
    played = bool(event["status"]["type"]["completed"])
    odds = competition.get("odds") or [{}]
    spread = odds[0].get("spread")
    return Game(
        week=week,
        home=_team(home),
        away=_team(away),
        home_score=int(home["score"]) if played else None,
        away_score=int(away["score"]) if played else None,
        # ESPN's spread is the home team's line, negative when it's favored.
        spread=None if played or spread is None else -float(spread),
        neutral=bool(competition.get("neutralSite")),
    )


def _team(side: dict[str, Any]) -> str:
    team = _abbreviation(side)
    if team not in AFC | NFC:
        raise EspnError(f"unknown NFL team {team!r}")
    return team


def _abbreviation(side: dict[str, Any]) -> str:
    abbreviation = str(side["team"]["abbreviation"])
    return _TEAM_NAMES.get(abbreviation, abbreviation)
