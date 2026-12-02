import json
from typing import Any

import httpx
import pytest

from fantasy_api.sources.sleeper import (
    PlayerStatus,
    SleeperError,
    fetch_season,
    parse_statuses,
    parse_week,
)


def row(
    first: str,
    last: str,
    position: str,
    team: str,
    week: int,
    stats: dict[str, Any],
    injury_status: str | None = None,
) -> dict[str, Any]:
    """A Sleeper stats row, trimmed to the fields we read plus a few we don't."""
    return {
        "category": "stat",
        "week": week,
        "season": "2026",
        "team": team,
        "player_id": f"{first}{last}",
        "player": {
            "first_name": first,
            "last_name": last,
            "position": position,
            "team": team,
            "injury_status": injury_status,
            "fantasy_positions": [position],
        },
        "stats": stats,
    }


def test_parse_week_keeps_offensive_players_who_played() -> None:
    rows = [
        row("Caleb", "Williams", "QB", "CHI", 12, {"gp": 1.0, "pass_yd": 345.0, "pass_td": 2.0}),
        row("Bench", "Player", "WR", "CHI", 12, {"rec": 0.0}),
        row("Some", "Lineman", "OL", "CHI", 12, {"gp": 1.0}),
        row("Kenneth", "Walker", "RB", "JAC", 12, {"gp": 1.0, "rush_yd": 80}, "Out"),
    ]

    lines = parse_week(json.dumps(rows))

    assert [line.name for line in lines] == ["Caleb Williams", "Kenneth Walker"]
    williams, walker = lines
    assert williams.stats == {"gp": 1.0, "pass_yd": 345.0, "pass_td": 2.0}
    assert (williams.position, williams.team, williams.week) == ("QB", "CHI", 12)
    assert walker.team == "JAX"
    assert walker.injury_status == "Out"
    assert walker.played_for == "JAX"


def test_parse_statuses_reads_players_who_did_not_play_too() -> None:
    rows = [
        row("Caleb", "Williams", "QB", "CHI", 12, {"gp": 1.0}),
        row("Puka", "Nacua", "WR", "LAR", 12, {}, "IR"),
        row("Kenneth", "Walker", "RB", "JAC", 12, {"gp": 1.0}, "Questionable"),
        row("Some", "Lineman", "OL", "CHI", 12, {}, "IR"),
    ]

    assert parse_statuses(json.dumps(rows)) == [
        PlayerStatus("Puka Nacua", "WR", "LAR", "IR"),
        PlayerStatus("Kenneth Walker", "RB", "JAX", "Questionable"),
    ]


@pytest.mark.parametrize("text", ["not json", '{"week": 1}', '[{"stats": {}}]'])
def test_parse_week_rejects_what_isnt_sleeper_stats(text: str) -> None:
    with pytest.raises(SleeperError):
        parse_week(text)


def sleeper(state: dict[str, Any], weeks: dict[int, list[dict[str, Any]]]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/state/nfl":
            return httpx.Response(200, json=state)
        week = int(request.url.path.rsplit("/", 1)[1])
        assert request.url.params.get_list("position[]") == ["QB", "RB", "WR", "TE"]
        if week not in weeks:
            return httpx.Response(500)
        return httpx.Response(200, json=weeks[week])

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


ALLEN = {"gp": 1.0, "pass_yd": 250.0}


@pytest.mark.anyio
async def test_fetch_season_reads_each_week_through_the_one_in_progress() -> None:
    state = {"season": "2026", "week": 3, "season_type": "regular"}
    weeks = {
        1: [row("Josh", "Allen", "QB", "BUF", 1, ALLEN)],
        2: [row("Josh", "Allen", "QB", "BUF", 2, ALLEN)],
        3: [],
    }

    async with sleeper(state, weeks) as client:
        season = await fetch_season(client)

    assert season.season == 2026
    assert season.through_week == 2
    assert [line.week for line in season.lines] == [1, 2]


@pytest.mark.anyio
async def test_fetch_season_keeps_one_status_per_player() -> None:
    state = {"season": "2026", "week": 2, "season_type": "regular"}
    weeks = {
        1: [
            row("Puka", "Nacua", "WR", "LAR", 1, {}, "IR"),
            row("Josh", "Allen", "QB", "BUF", 1, ALLEN),
        ],
        2: [row("Puka", "Nacua", "WR", "LAR", 2, {}, "IR")],
    }

    async with sleeper(state, weeks) as client:
        season = await fetch_season(client)

    assert season.statuses == [PlayerStatus("Puka Nacua", "WR", "LAR", "IR")]


@pytest.mark.anyio
async def test_after_the_regular_season_every_week_is_read() -> None:
    state = {"season": "2026", "week": 2, "season_type": "post"}
    weeks: dict[int, list[dict[str, Any]]] = {week: [] for week in range(1, 19)}

    async with sleeper(state, weeks) as client:
        season = await fetch_season(client)

    assert season.through_week == 0


@pytest.mark.anyio
async def test_fetch_season_fails_when_a_week_cannot_be_read() -> None:
    state = {"season": "2026", "week": 2, "season_type": "regular"}

    async with sleeper(state, {1: []}) as client:
        with pytest.raises(SleeperError, match="HTTP 500"):
            await fetch_season(client)
