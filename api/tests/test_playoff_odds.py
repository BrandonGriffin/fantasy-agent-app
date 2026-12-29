from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from fantasy_api.best_ball.combos import AFC, NFC
from fantasy_api.best_ball.odds import (
    AdjustedForecasts,
    Forecast,
    adjusted_bracket,
    apply_adjustments,
    forecast,
    odds_response,
    playoff_odds_cache,
)
from fantasy_api.best_ball.routes import playoff_odds
from fantasy_api.best_ball.seeding import Bracket, Game
from fantasy_api.cache import Cached, RefreshableCache
from fantasy_api.config import Settings
from fantasy_api.main import create_app
from fantasy_api.sources import espn

FIXTURES = Path(__file__).parent / "fixtures"
FETCHED_AT = datetime(2026, 11, 30, 18, 0, tzinfo=UTC)


def scoreboard(week: int) -> str:
    return (FIXTURES / f"espn_scoreboard_week{week}.json").read_text(encoding="utf-8")


GAMES = [game for week in (5, 12, 13) for game in espn.parse_week(scoreboard(week))]


def test_adjustments_move_ratings_and_the_lines_of_games_with_a_spread() -> None:
    games = [
        Game(week=13, home="BUF", away="MIA", spread=3.0),
        Game(week=14, home="KC", away="DEN"),
    ]
    ratings = {team: 0.0 for team in AFC | NFC} | {"BUF": 5.0}

    moved_games, moved_ratings = apply_adjustments(games, ratings, {"BUF": 2.0, "MIA": -1.0})

    assert moved_games == [
        Game(week=13, home="BUF", away="MIA", spread=6.0),
        Game(week=14, home="KC", away="DEN"),
    ]
    assert moved_ratings["BUF"] == 7.0
    assert moved_ratings["MIA"] == -1.0
    assert moved_ratings["KC"] == 0.0


def test_forecast_keeps_the_unadjusted_ratings_and_the_adjustments_apart() -> None:
    result = forecast(2026, GAMES, {"KC": -3.0}, runs=100)

    assert result.season == 2026
    assert result.adjustments == {"KC": -3.0}
    assert result.ratings["KC"] == forecast(2026, GAMES, runs=100).ratings["KC"]
    assert result.odds.runs == 100


def test_forecast_is_the_same_for_the_same_schedule() -> None:
    assert forecast(2026, GAMES, runs=100) == forecast(2026, GAMES, runs=100)


def test_response_lists_every_team_by_conference_with_its_odds() -> None:
    response = odds_response(Cached(forecast(2026, GAMES, {"KC": -3.0}, runs=100), FETCHED_AT))

    assert response.fetched_at == FETCHED_AT
    assert response.season == 2026
    assert response.runs == 100
    assert response.games_left == 3
    assert response.adjustments == {"KC": -3.0}
    assert len(response.teams) == 32
    assert [row.conference for row in response.teams] == ["AFC"] * 16 + ["NFC"] * 16
    [kc] = [row for row in response.teams if row.team == "KC"]
    assert kc.adjustment == -3.0
    afc = response.teams[:16]
    assert [row.playoffs for row in afc] == sorted((row.playoffs for row in afc), reverse=True)


def test_response_lists_super_bowl_matchups_most_likely_first() -> None:
    response = odds_response(Cached(forecast(2026, GAMES, runs=200), FETCHED_AT))

    odds = [matchup.odds for matchup in response.super_bowls]
    assert odds == sorted(odds, reverse=True)
    assert sum(odds) == pytest.approx(1.0)
    assert all(m.afc in AFC and m.nfc in NFC for m in response.super_bowls)


@pytest.mark.anyio
async def test_cache_loads_this_seasons_schedule_from_espn() -> None:
    seasons: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        seasons.add(request.url.params["dates"])
        week = int(request.url.params["week"])
        if week in {5, 12, 13}:
            return httpx.Response(200, text=scoreboard(week))
        return httpx.Response(200, json={"week": {"number": week}, "events": []})

    cache = playoff_odds_cache(
        today=lambda: date(2027, 1, 2),
        new_client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        runs=100,
    )

    cached = await cache.get()

    assert seasons == {"2026"}
    assert cached.value.season == 2026
    assert cached.value.games == GAMES
    assert cached.value.odds.runs == 100


class FakeEspn:
    """Builds a forecast from the fixture games, or raises `error`, and counts the loads."""

    def __init__(self) -> None:
        self.loads = 0
        self.error: Exception | None = None

    async def __call__(self) -> Forecast:
        self.loads += 1
        if self.error is not None:
            raise self.error
        return forecast(2026, GAMES, runs=100)


def client_with(load: FakeEspn) -> TestClient:
    app = create_app(Settings(_env_file=None))
    cache = RefreshableCache(load, clock=lambda: FETCHED_AT)
    app.dependency_overrides[playoff_odds] = lambda: cache
    return TestClient(app)


def test_odds_route_returns_the_cached_forecast() -> None:
    load = FakeEspn()

    with client_with(load) as client:
        first = client.get("/best-ball/playoff/odds")
        second = client.get("/best-ball/playoff/odds")

    assert first.status_code == 200
    body = first.json()
    assert body["fetched_at"] == "2026-11-30T18:00:00Z"
    assert body["season"] == 2026
    assert body["runs"] == 100
    assert body["adjustments"] == {}
    assert len(body["teams"]) == 32
    assert second.json() == body
    assert load.loads == 1


def test_odds_route_re_simulates_with_your_adjustments() -> None:
    with client_with(FakeEspn()) as client:
        response = client.get("/best-ball/playoff/odds", params={"adjust": ["kc:-3", "BUF:2.5"]})

    assert response.status_code == 200
    body = response.json()
    assert body["adjustments"] == {"BUF": 2.5, "KC": -3.0}
    assert body["runs"] == 100
    [kc] = [row for row in body["teams"] if row["team"] == "KC"]
    assert kc["adjustment"] == -3.0


@pytest.mark.parametrize("adjust", ["KC", "KC:lots", "XYZ:3", "KC:15", "KC:1&KC:2"])
def test_odds_route_rejects_bad_adjustments(adjust: str) -> None:
    with client_with(FakeEspn()) as client:
        response = client.get("/best-ball/playoff/odds", params={"adjust": adjust.split("&")})

    assert response.status_code == 422


def test_refresh_reloads_the_schedule() -> None:
    load = FakeEspn()

    with client_with(load) as client:
        client.get("/best-ball/playoff/odds")
        response = client.post("/best-ball/playoff/odds/refresh")

    assert response.status_code == 200
    assert response.json()["season"] == 2026
    assert load.loads == 2


def test_an_espn_failure_is_a_bad_gateway() -> None:
    load = FakeEspn()
    load.error = espn.EspnError("ESPN returned HTTP 503 for week 7")

    with client_with(load) as client:
        response = client.get("/best-ball/playoff/odds")

    assert response.status_code == 502
    assert "503" in response.json()["detail"]


@pytest.mark.anyio
async def test_adjusted_forecasts_reuse_a_re_simulation_for_the_same_adjustments() -> None:
    base = Cached(forecast(2026, GAMES, runs=100), FETCHED_AT)
    forecasts = AdjustedForecasts()

    first = await forecasts.get(base, {"KC": -3.0})
    again = await forecasts.get(base, {"KC": -3.0})
    other = await forecasts.get(base, {"KC": 3.0})

    assert again.value is first.value
    assert other.value is not first.value
    assert first.value.adjustments == {"KC": -3.0}
    assert first.fetched_at == FETCHED_AT
    assert await forecasts.get(base, {}) is base


@pytest.mark.anyio
async def test_adjusted_forecasts_keep_only_the_most_recent_few() -> None:
    base = Cached(forecast(2026, GAMES, runs=50), FETCHED_AT)
    forecasts = AdjustedForecasts(size=2)

    oldest = await forecasts.get(base, {"KC": 1.0})
    await forecasts.get(base, {"KC": 2.0})
    await forecasts.get(base, {"KC": 3.0})

    assert (await forecasts.get(base, {"KC": 1.0})).value is not oldest.value


BRACKET = Bracket(
    afc=("BUF", "DEN", "JAX", "CIN", "KC", "PIT", "NE"),
    nfc=("SF", "CHI", "CAR", "NYG", "DET", "MIN", "SEA"),
    games=(
        Game(week=1, home="DEN", away="NE", home_score=20, away_score=23),
        Game(week=1, home="CIN", away="KC", spread=1.5),
    ),
)
PLAYED = [game for game in GAMES if game.played]


def test_games_left_counts_the_playoff_games_still_to_come() -> None:
    response = odds_response(Cached(forecast(2026, PLAYED, bracket=BRACKET, runs=50), FETCHED_AT))

    assert response.games_left == 12
    assert next(row for row in response.teams if row.team == "DEN").super_bowl == 0


@pytest.mark.anyio
async def test_adjusted_forecasts_keep_the_bracket_and_move_its_lines() -> None:
    base = Cached(forecast(2026, PLAYED, bracket=BRACKET, runs=50), FETCHED_AT)

    adjusted = await AdjustedForecasts().get(base, {"CIN": -14.0})

    assert adjusted.value.bracket == BRACKET
    moved = adjusted_bracket(BRACKET, base.value.ratings, {"CIN": -14.0})
    assert moved is not None
    assert [game.spread for game in moved.games] == [None, -12.5]


@pytest.mark.anyio
async def test_cache_reads_the_bracket_once_every_regular_season_game_is_final(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    schedule = list(GAMES)

    async def fetch_season(client: httpx.AsyncClient, season: int) -> list[Game]:
        return schedule

    async def fetch_bracket(client: httpx.AsyncClient, season: int) -> Bracket:
        return BRACKET

    monkeypatch.setattr(espn, "fetch_season", fetch_season)
    monkeypatch.setattr(espn, "fetch_bracket", fetch_bracket)
    cache = playoff_odds_cache(today=lambda: date(2027, 1, 12), runs=50)

    during = await cache.get()
    schedule[:] = PLAYED
    after = await cache.refresh()

    assert during.value.bracket is None
    assert after.value.bracket == BRACKET
