import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from fantasy_api.best_ball import drafters
from fantasy_api.config import Settings
from fantasy_api.main import create_app

MINI = "$3 Drafters NFL Early Mini Best Ball Championship"
MINI_2 = "$5 Drafters NFL Early Mini II Best Ball Championship"


def contest(league_id: int, name: str, rank: int, payout: float, **extra: Any) -> dict[str, Any]:
    return {
        "league_id": league_id,
        "user_id": 1,
        "team_name": "fixture-me (2)",
        "slug": f"abc-fixture-me-{league_id}",
        "lg_code": f"code{league_id}",
        "tour_code": "tour-a",
        "lg_name": name,
        "lg_fee": 3,
        "team_total": 1900.5 - rank,
        "tour_rank": rank,
        "tour_entrants": 9000,
        "payout": payout,
        "updated_at": 1788859568237,
        **extra,
    }


def pasted(*bodies: dict[str, Any]) -> str:
    return "\n".join(json.dumps(body) for body in bodies)


def contests(*rows: dict[str, Any]) -> dict[str, Any]:
    return {"status": "success", "contests": list(rows)}


def test_names_match_the_sheet_labels() -> None:
    assert drafters.tournament_name(MINI) == "$3 Drafters Early Mini"
    assert drafters.tournament_name(MINI_2) == "$5 Drafters Early Mini II"


def test_parse_keeps_my_numbers_and_drops_names_and_ids() -> None:
    capture = drafters.parse_capture(
        "copied:\n" + pasted(contests(contest(1, MINI, 165, 12)), {"other": True})
    )

    [entry] = capture.entries
    assert capture.unrecognized == 1
    assert entry.league_id == 1
    assert entry.tournament == "$3 Drafters Early Mini"
    assert (entry.place, entry.entrants, entry.payout) == (165, 9000, 12.0)
    assert entry.updated_at == datetime(2026, 9, 8, 9, 26, 8, 237000, tzinfo=UTC)
    assert "fixture-me" not in repr(entry)


def test_board_counts_paid_teams_as_advancing(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    first = contests(contest(1, MINI, 165, 12), contest(2, MINI, 700, 6), contest(3, MINI, 2000, 0))
    second = contests(contest(4, MINI_2, 132, 22.5), contest(5, MINI_2, 1500, 0))
    drafters.save_capture(db, drafters.parse_capture(pasted(first, second)))
    drafters.save_capture(db, drafters.parse_capture(pasted(contests(contest(2, MINI, 900, 0)))))

    board = drafters.load_board(db)

    mini, mini_2 = board.tournaments
    assert (mini.name, mini.entries, mini.advancing, mini.payouts) == (
        "$3 Drafters Early Mini",
        3,
        1,
        12.0,
    )
    assert (mini_2.entries, mini_2.advancing, mini_2.payouts, mini_2.best_place) == (
        2,
        1,
        22.5,
        132,
    )
    assert [team.league_id for team in board.teams] == [1, 2, 3, 4, 5]


def client(db: Path | None) -> TestClient:
    return TestClient(create_app(Settings(_env_file=None, best_ball_db=db)))


def test_routes_import_and_show_the_board(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    db.touch()
    with client(db) as api:
        imported = api.post(
            "/best-ball/leaderboards/drafters",
            json={"text": pasted(contests(contest(1, MINI, 165, 12)))},
        )
        board = api.get("/best-ball/leaderboards/drafters").json()
        empty = api.post("/best-ball/leaderboards/drafters", json={"text": '{"a": 1}'})
        broken = api.post(
            "/best-ball/leaderboards/drafters", json={"text": '{"contests": [{"payout": 1}]}'}
        )

    assert imported.json() == {"teams": 1, "unrecognized": 0}
    assert board["tournaments"][0]["advancing"] == 1
    assert empty.status_code == 422
    assert broken.status_code == 422
    assert "whole body" in broken.json()["detail"]


def test_routes_need_the_league_database() -> None:
    with client(None) as api:
        assert api.get("/best-ball/leaderboards/drafters").status_code == 503
