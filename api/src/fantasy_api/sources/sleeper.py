"""Fetch this season's weekly player stats from Sleeper's public API.

Sleeper's API needs no login but isn't documented or promised to stay the same, so a
response that doesn't look right raises SleeperError and callers fall back to ADP alone.

The state endpoint says which season and week it is. Each week's stats come from the
endpoint that embeds the player's name, position and team in every row, so there's no need
for Sleeper's 5 MB player list. Only offensive starters are asked for, and only rows for
games the player took part in (gp) are kept.
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx

from fantasy_api import normalize

_STATE_URL = "https://api.sleeper.app/v1/state/nfl"
_STATS_URL = "https://api.sleeper.app/stats/nfl/{season}/{week}"
_TIMEOUT_SECONDS = 20
_POSITIONS = ("QB", "RB", "WR", "TE")
REGULAR_SEASON_WEEKS = 18


class SleeperError(Exception):
    """Sleeper couldn't be reached, or sent something that isn't what we expect."""


@dataclass(frozen=True)
class SeasonWeek:
    season: int
    week: int  # the week in progress, or the last week once the regular season is over
    regular: bool  # the regular season is still being played


@dataclass(frozen=True)
class StatLine:
    name: str
    position: str
    team: str  # the player's team now, which can differ from the one he played for
    week: int
    stats: dict[str, float]
    injury_status: str | None = None  # Sleeper's, as of the week's last update, e.g. "Out"


@dataclass(frozen=True)
class SeasonStats:
    season: int
    through_week: int  # the latest week with stats
    lines: list[StatLine]


def sleeper_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT_SECONDS)


async def fetch_state(client: httpx.AsyncClient) -> SeasonWeek:
    data = _json(await _get(client, _STATE_URL, {}))
    try:
        return SeasonWeek(
            season=int(data["season"]),
            week=int(data["week"]),
            regular=data["season_type"] == "regular",
        )
    except (ValueError, TypeError, KeyError) as err:
        raise SleeperError(f"response is not Sleeper's NFL state ({type(err).__name__})") from err


async def fetch_season(client: httpx.AsyncClient, *, max_concurrent: int = 6) -> SeasonStats:
    """Every regular-season week played so far, through the week in progress."""
    state = await fetch_state(client)
    last = state.week if state.regular else REGULAR_SEASON_WEEKS
    request_slots = asyncio.Semaphore(max_concurrent)

    async def fetch_one(week: int) -> list[StatLine]:
        async with request_slots:
            return parse_week(await fetch_week(client, state.season, week))

    try:
        async with asyncio.TaskGroup() as tasks:
            weeks = [tasks.create_task(fetch_one(week)) for week in range(1, last + 1)]
    except* SleeperError as failed:
        raise failed.exceptions[0] from None
    lines = [line for week in weeks for line in week.result()]
    return SeasonStats(
        season=state.season,
        through_week=max((line.week for line in lines), default=0),
        lines=lines,
    )


async def fetch_week(client: httpx.AsyncClient, season: int, week: int) -> str:
    params = {"season_type": "regular", "position[]": list(_POSITIONS)}
    return await _get(client, _STATS_URL.format(season=season, week=week), params)


def parse_week(text: str) -> list[StatLine]:
    rows = _json(text)
    if not isinstance(rows, list):
        raise SleeperError("response is not a list of Sleeper stat rows")
    try:
        return [line for row in rows if (line := _parse_row(row)) is not None]
    except (ValueError, TypeError, KeyError) as err:
        raise SleeperError(f"response is not Sleeper stats ({type(err).__name__})") from err


def _parse_row(row: dict[str, Any]) -> StatLine | None:
    stats = row["stats"]
    player = row["player"]
    if not stats.get("gp") or player.get("position") not in _POSITIONS:
        return None
    return StatLine(
        name=f"{player['first_name']} {player['last_name']}",
        position=player["position"],
        team=normalize.nfl_team(player.get("team") or row.get("team") or ""),
        week=int(row["week"]),
        stats={key: float(value) for key, value in stats.items() if _is_number(value)},
        injury_status=player.get("injury_status"),
    )


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


async def _get(client: httpx.AsyncClient, url: str, params: dict[str, Any]) -> str:
    try:
        response = await client.get(url, params=params)
    except httpx.HTTPError as err:
        raise SleeperError(f"could not reach Sleeper: {type(err).__name__}") from err
    if not response.is_success:
        raise SleeperError(f"Sleeper returned HTTP {response.status_code}")
    return response.text


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as err:
        raise SleeperError("Sleeper's response is not JSON") from err
