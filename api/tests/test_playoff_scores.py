import json
from datetime import date

import httpx
import pytest

from fantasy_api import normalize
from fantasy_api.best_ball.lineup_sim import PlayerPoints, simulate_round
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.player_stats import injury_statuses
from fantasy_api.best_ball.playoff_scores import (
    PlayerRound,
    PlayoffRound,
    player_rounds,
    playoff_rounds_cache,
)
from fantasy_api.best_ball.seeding import Game, LiveGame
from fantasy_api.sources.google_sheet import PlayerInfo
from fantasy_api.sources.sleeper import PlayerStatus, StatLine

MAHOMES = PlayerInfo(name="Patrick Mahomes", position="QB", nfl_team="KC")
KELCE = PlayerInfo(name="Travis Kelce", position="TE", nfl_team="KC")
CHASE = PlayerInfo(name="Ja'Marr Chase", position="WR", nfl_team="CIN")
ALLEN = PlayerInfo(name="Josh Allen", position="QB", nfl_team="BUF")
KC_AT_CIN = Game(week=1, home="CIN", away="KC")


def line(name: str, position: str, team: str, **stats: float) -> StatLine:
    return StatLine(name=name, position=position, team=team, week=1, stats=stats)


def under_way(left: float, *lines: StatLine, out: str | None = None) -> PlayoffRound:
    statuses = [PlayerStatus(out, "TE", "KC", "Out")] if out else []
    return PlayoffRound(1, [LiveGame(KC_AT_CIN, left)], list(lines), statuses)


def test_points_use_each_sites_scoring() -> None:
    played = under_way(0.25, line("Travis Kelce", "TE", "KC", rec=10, rec_yd=100, fum_lost=1))

    draftkings = player_rounds(Platform.DRAFTKINGS, played, normalize.player_name)(KELCE)
    underdog = player_rounds(Platform.UNDERDOG, played, normalize.player_name)(KELCE)

    assert draftkings == PlayerRound(points=22.0, left=0.25)
    assert underdog == PlayerRound(points=13.0, left=0.25)


@pytest.mark.parametrize(
    ("info", "played", "left"),
    [
        (ALLEN, under_way(1.0), 0.0),
        (KELCE, under_way(1.0), 1.0),
        (KELCE, under_way(0.75), 0.75),
        (KELCE, under_way(0.5), 0.0),
        (KELCE, under_way(0.75, out="Travis Kelce"), 0.0),
    ],
    ids=["not playing", "before kickoff", "no stats yet", "no stats by halftime", "out"],
)
def test_who_has_nothing_left(info: PlayerInfo, played: PlayoffRound, left: float) -> None:
    look_up = player_rounds(Platform.DRAFTKINGS, played, normalize.player_name)

    assert look_up(info) == PlayerRound(points=0.0, left=left)


def test_statuses_from_the_season_count_until_his_own_game_starts() -> None:
    earlier = injury_statuses(
        [PlayerStatus("Travis Kelce", "TE", "KC", "Out")], normalize.player_name
    )
    another = LiveGame(Game(week=1, home="BUF", away="MIA"), 0.0)

    def left(kelces_game: float) -> float:
        played = PlayoffRound(1, [another, LiveGame(KC_AT_CIN, kelces_game)])
        return player_rounds(Platform.DRAFTKINGS, played, normalize.player_name, earlier)(
            KELCE
        ).left

    assert left(1.0) == 0
    assert left(0.9) == 0.9


def simulate(
    rounds: dict[PlayerInfo, PlayerRound], left: float, advancing: int = 1
) -> list[tuple[float, float, int]]:
    results = simulate_round(
        Platform.DRAFTKINGS,
        [[MAHOMES, KELCE], [CHASE], [ALLEN]],
        {info: PlayerPoints(mean=15.0, sd=7.0) for info in (MAHOMES, KELCE, CHASE)},
        rounds,
        [LiveGame(KC_AT_CIN, left)],
        {},
        advancing,
    )
    return [(result.points, result.win, result.players_left) for result in results]


def test_a_finished_round_is_decided_by_the_points() -> None:
    final = {
        MAHOMES: PlayerRound(12.0, 0),
        KELCE: PlayerRound(9.0, 0),
        CHASE: PlayerRound(30.0, 0),
        ALLEN: PlayerRound(0.0, 0),
    }

    assert simulate(final, 0) == [(21.0, 0, 0), (30.0, 1, 0), (0.0, 0, 0)]
    assert [win for _, win, _ in simulate(final, 0, advancing=2)] == [1, 1, 0]


def test_a_round_under_way_keeps_its_points_and_simulates_the_rest() -> None:
    def chase_wins(left: float) -> float:
        rounds = {
            MAHOMES: PlayerRound(12.0, left),
            KELCE: PlayerRound(9.0, left),
            CHASE: PlayerRound(30.0, left),
            ALLEN: PlayerRound(0.0, 0),
        }
        [kansas_city, cincinnati, buffalo] = simulate(rounds, left)
        assert (kansas_city[0], kansas_city[2]) == (21.0, 2)
        assert buffalo[1] == 0
        return cincinnati[1]

    assert chase_wins(0.02) > chase_wins(0.3) > chase_wins(1.0)


def event(home: str, away: str, state: str) -> dict[str, object]:
    return {
        "status": {
            "period": 2,
            "clock": 0.0,
            "type": {"completed": state == "post", "state": state},
        },
        "competitions": [
            {
                "competitors": [
                    {"homeAway": "home", "score": 3, "team": {"abbreviation": home}},
                    {"homeAway": "away", "score": 7, "team": {"abbreviation": away}},
                ]
            }
        ],
    }


@pytest.mark.anyio
async def test_stats_are_only_read_for_rounds_that_have_started() -> None:
    stats_read: list[str] = []

    def espn(request: httpx.Request) -> httpx.Response:
        events = {
            "1": [event("CIN", "KC", "in")],
            "2": [event("BUF", "KC", "pre")],
        }.get(request.url.params["week"], [])
        return httpx.Response(200, json={"events": events})

    def sleeper(request: httpx.Request) -> httpx.Response:
        assert request.url.params["season_type"] == "post"
        stats_read.append(request.url.path)
        player = {"first_name": "Travis", "last_name": "Kelce", "position": "TE", "team": "KC"}
        row = {"week": 1, "team": "KC", "player": player, "stats": {"gp": 1, "rec": 4}}
        return httpx.Response(200, text=json.dumps([row]))

    cache = playoff_rounds_cache(
        today=lambda: date(2027, 1, 17),
        new_espn=lambda: httpx.AsyncClient(transport=httpx.MockTransport(espn)),
        new_sleeper=lambda: httpx.AsyncClient(transport=httpx.MockTransport(sleeper)),
    )

    rounds = (await cache.get()).value

    assert stats_read == ["/stats/nfl/2026/1"]
    assert rounds[1].started and not rounds[1].finished
    assert [line.name for line in rounds[1].lines] == ["Travis Kelce"]
    assert not rounds[2].started
