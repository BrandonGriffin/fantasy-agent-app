"""Fetch the NFL regular-season schedule, scores and betting lines from ESPN's public API.

The scoreboard needs no login. Each week's response lists every game with its status and,
for games in the next week or so, the sportsbook line ESPN shows.
"""

import asyncio
import json
from datetime import date
from typing import Any

import httpx

from fantasy_api.best_ball.combos import AFC, NFC
from fantasy_api.best_ball.seeding import Game

_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
_REGULAR_SEASON = "2"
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


async def fetch_week(client: httpx.AsyncClient, season: int, week: int) -> str:
    params = {"seasontype": _REGULAR_SEASON, "week": str(week), "dates": str(season)}
    try:
        response = await client.get(_SCOREBOARD_URL, params=params)
    except httpx.HTTPError as err:
        raise EspnError(f"could not reach ESPN: {type(err).__name__}") from err
    if not response.is_success:
        raise EspnError(f"ESPN returned HTTP {response.status_code} for week {week}")
    return response.text


def parse_week(text: str) -> list[Game]:
    try:
        data = json.loads(text)
        week = int(data["week"]["number"])
        return [_parse_game(week, event) for event in data["events"]]
    except (ValueError, TypeError, KeyError) as err:
        raise EspnError(f"response is not an ESPN scoreboard ({type(err).__name__})") from err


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
    abbreviation = str(side["team"]["abbreviation"])
    team = _TEAM_NAMES.get(abbreviation, abbreviation)
    if team not in AFC | NFC:
        raise EspnError(f"unknown NFL team {abbreviation!r}")
    return team
