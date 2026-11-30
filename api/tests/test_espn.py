import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from fantasy_api.best_ball.seeding import Game
from fantasy_api.sources import espn
from fantasy_api.sources.espn import EspnError

FIXTURES = Path(__file__).parent / "fixtures"


def scoreboard(week: int) -> str:
    return (FIXTURES / f"espn_scoreboard_week{week}.json").read_text(encoding="utf-8")


def test_parse_week_reads_final_scores() -> None:
    games = espn.parse_week(scoreboard(5))

    assert Game(week=5, home="GB", away="CHI", home_score=31, away_score=7) in games


def test_parse_week_keeps_ties_and_spells_washington_was() -> None:
    games = espn.parse_week(scoreboard(5))

    assert Game(week=5, home="WAS", away="NYG", home_score=27, away_score=27) in games


def test_parse_week_marks_international_games_neutral() -> None:
    games = espn.parse_week(scoreboard(5))

    assert Game(week=5, home="JAX", away="PHI", home_score=19, away_score=17, neutral=True) in games


def test_parse_week_turns_espn_spreads_into_points_the_home_team_is_favored_by() -> None:
    games = espn.parse_week(scoreboard(12)) + espn.parse_week(scoreboard(13))

    assert Game(week=12, home="TB", away="CAR", spread=3.5) in games
    assert Game(week=13, home="LAR", away="KC", spread=-2.5) in games
    assert Game(week=13, home="SEA", away="DAL", spread=6.5) in games


def test_parse_week_ignores_the_zero_scores_of_games_not_played_yet() -> None:
    [game] = [g for g in espn.parse_week(scoreboard(12)) if g.home == "TB"]

    assert not game.played


def test_parse_week_rejects_a_team_it_does_not_know() -> None:
    data = json.loads(scoreboard(13))
    data["events"][0]["competitions"][0]["competitors"][0]["team"]["abbreviation"] = "XYZ"

    with pytest.raises(EspnError, match="XYZ"):
        espn.parse_week(json.dumps(data))


def test_parse_week_rejects_a_response_that_is_not_a_scoreboard() -> None:
    with pytest.raises(EspnError):
        espn.parse_week("<html>Service unavailable</html>")


@pytest.mark.parametrize(
    ("today", "season"),
    [(date(2026, 11, 30), 2026), (date(2027, 1, 9), 2026), (date(2027, 3, 1), 2027)],
)
def test_season_for_counts_january_and_february_as_last_season(today: date, season: int) -> None:
    assert espn.season_for(today) == season


@pytest.mark.anyio
async def test_fetch_season_reads_every_regular_season_week() -> None:
    weeks: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "site.api.espn.com"
        assert request.url.params["seasontype"] == "2"
        assert request.url.params["dates"] == "2026"
        week = request.url.params["week"]
        weeks.append(week)
        if week in {"5", "12", "13"}:
            return httpx.Response(200, text=scoreboard(int(week)))
        return httpx.Response(200, json={"week": {"number": int(week)}, "events": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        games = await espn.fetch_season(client, 2026)

    assert sorted(map(int, weeks)) == list(range(1, 19))
    assert len(games) == 8
    assert [game.week for game in games] == sorted(game.week for game in games)


@pytest.mark.anyio
async def test_fetch_season_fails_when_a_week_cannot_be_read() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["week"] == "7":
            return httpx.Response(503)
        return httpx.Response(200, json={"week": {"number": 1}, "events": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(EspnError, match="503"):
            await espn.fetch_season(client, 2026)
