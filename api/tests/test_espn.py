import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from fantasy_api.best_ball.seeding import Bracket, Game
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


AFC_SEEDS = ("BUF", "DEN", "JAX", "CIN", "KC", "PIT", "NE")
NFC_SEEDS = ("SF", "CHI", "CAR", "NYG", "DET", "MIN", "SEA")


def standings() -> str:
    def entries(seeds: tuple[str, ...], missed: str) -> list[dict[str, object]]:
        return [
            {
                "team": {"abbreviation": team},
                "stats": [{"name": "wins", "value": 9.0}, {"name": "playoffSeed", "value": seed}],
            }
            for seed, team in reversed(list(enumerate((*seeds, missed), start=1)))
        ]

    return json.dumps(
        {
            "children": [
                {"abbreviation": "AFC", "standings": {"entries": entries(AFC_SEEDS, "CLE")}},
                {"abbreviation": "NFC", "standings": {"entries": entries(NFC_SEEDS, "WSH")}},
            ]
        }
    )


def playoff_event(
    home: str, away: str, score: tuple[int, int] | None = None, clock: tuple[int, float] = (0, 0)
) -> dict[str, object]:
    home_score, away_score = score or (0, 0)
    state = "post" if score else "in" if clock[0] else "pre"
    return {
        "status": {
            "period": clock[0],
            "clock": clock[1],
            "type": {"completed": score is not None, "state": state},
        },
        "competitions": [
            {
                "competitors": [
                    {"homeAway": "home", "score": home_score, "team": {"abbreviation": home}},
                    {"homeAway": "away", "score": away_score, "team": {"abbreviation": away}},
                ]
            }
        ],
    }


def test_parse_seeds_puts_each_conference_in_seed_order() -> None:
    assert espn.parse_seeds(standings()) == (AFC_SEEDS, NFC_SEEDS)


def test_parse_seeds_rejects_a_response_without_them() -> None:
    with pytest.raises(EspnError, match="standings"):
        espn.parse_seeds(json.dumps({"children": []}))


async def fetch_bracket(wild_card: list[dict[str, object]]) -> tuple[Bracket, list[str]]:
    weeks: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/standings"):
            return httpx.Response(200, text=standings())
        assert request.url.params["seasontype"] == "3"
        week = request.url.params["week"]
        weeks.append(week)
        events = {"1": wild_card, "2": [playoff_event("BUF", "TBD")]}.get(week, [])
        return httpx.Response(200, json={"events": events})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await espn.fetch_bracket(client, 2026), weeks


@pytest.mark.anyio
async def test_fetch_bracket_reads_the_games_set_so_far_and_skips_the_pro_bowl() -> None:
    bracket, weeks = await fetch_bracket(
        [playoff_event("DEN", "NE", (20, 23)), playoff_event("CIN", "KC")]
    )

    assert (bracket.afc, bracket.nfc) == (AFC_SEEDS, NFC_SEEDS)
    assert bracket.games == (
        Game(week=1, home="DEN", away="NE", home_score=20, away_score=23),
        Game(week=1, home="CIN", away="KC"),
    )
    assert sorted(weeks) == ["1", "2", "3", "5"]


@pytest.mark.anyio
async def test_fetch_bracket_rejects_wild_card_games_the_seeds_do_not_make() -> None:
    with pytest.raises(EspnError, match="don't match the seeds"):
        await fetch_bracket([playoff_event("DEN", "KC")])


@pytest.mark.parametrize(
    ("event", "left"),
    [
        (playoff_event("DEN", "NE"), 1.0),
        (playoff_event("DEN", "NE", clock=(1, 900.0)), 1.0),
        (playoff_event("DEN", "NE", clock=(2, 0.0)), 0.5),
        (playoff_event("DEN", "NE", clock=(4, 360.0)), 0.1),
        (playoff_event("DEN", "NE", clock=(5, 600.0)), 0.05),
        (playoff_event("DEN", "NE", (20, 23)), 0.0),
    ],
)
def test_playoff_games_say_how_much_is_left(event: dict[str, object], left: float) -> None:
    [game] = espn.parse_playoff_round(1, json.dumps({"events": [event]}))

    assert game.left == pytest.approx(left)
