from pathlib import Path

from fastapi.testclient import TestClient
from league_db import ME, write_league

from fantasy_api.best_ball.leaderboard_routes import DashboardCache
from fantasy_api.config import Settings
from fantasy_api.main import create_app


def league_client(db: Path | None, username: str | None = ME) -> TestClient:
    app = create_app(
        Settings(
            _env_file=None,
            best_ball_db=db,
            draftkings_username=username,
            draftkings_watched_usernames=["user01"],
        )
    )
    app.state.leaderboard_dashboard = DashboardCache(runs=200)
    return TestClient(app)


def stored_league(tmp_path: Path) -> Path:
    db = tmp_path / "bestball.sqlite3"
    totals = [(ME, 300.0), ("user01", 290.0), ("user02", 280.0)]
    weekly = {ME: [150.0, 150.0], "user01": [140.0, 150.0], "user02": [180.0, 100.0]}
    write_league(db, 101, totals, weekly, weeks_total=4, advancing_spots=1)
    return db


def test_dashboard_returns_a_card_per_league(tmp_path: Path) -> None:
    with league_client(stored_league(tmp_path)) as client:
        body = client.get("/best-ball/leaderboards/dashboard").json()

    [card] = body["leagues"]
    assert body["season"] == 2026
    assert body["fetched_at"] is None
    assert card["league_id"] == 101
    assert card["margin"] == 10.0
    assert card["watched_opponents"] == ["user01"]
    assert len(card["weeks"]) == 2


def test_dashboard_is_rebuilt_only_when_the_data_changes(tmp_path: Path) -> None:
    db = stored_league(tmp_path)
    with league_client(db) as client:
        first = client.get("/best-ball/leaderboards/dashboard").json()
        again = client.get("/best-ball/leaderboards/dashboard").json()
        write_league(db, 102, [(ME, 50.0), ("user01", 40.0)], {ME: [50.0]})
        changed = client.get("/best-ball/leaderboards/dashboard").json()

    assert again == first
    assert [card["league_id"] for card in changed["leagues"]] == [101, 102]


def test_dashboard_needs_the_league_database(tmp_path: Path) -> None:
    with league_client(None) as client:
        missing = client.get("/best-ball/leaderboards/dashboard")
    with league_client(tmp_path / "nope.sqlite3") as client:
        absent = client.get("/best-ball/leaderboards/dashboard")

    assert missing.status_code == absent.status_code == 503
    assert "BEST_BALL_DB" in missing.json()["detail"]


def test_dashboard_needs_my_username(tmp_path: Path) -> None:
    with league_client(stored_league(tmp_path), username=None) as client:
        response = client.get("/best-ball/leaderboards/dashboard")

    assert response.status_code == 503
    assert "DRAFTKINGS_USERNAME" in response.json()["detail"]


def test_top_weeks_marks_mine_and_can_show_only_mine(tmp_path: Path) -> None:
    with league_client(stored_league(tmp_path)) as client:
        everyone = client.get("/best-ball/leaderboards/top-weeks", params={"limit": 2}).json()
        mine = client.get("/best-ball/leaderboards/top-weeks", params={"mine": True}).json()

    assert [(s["username"], s["points"], s["mine"]) for s in everyone["scores"]] == [
        ("user02", 180.0, False),
        (ME, 150.0, True),
    ]
    assert {s["username"] for s in mine["scores"]} == {ME}


def test_large_responses_are_compressed_for_phones(tmp_path: Path) -> None:
    db = stored_league(tmp_path)
    for league_id in range(102, 110):
        write_league(db, league_id, [(ME, 50.0), ("user01", 40.0)], {ME: [50.0]})
    with league_client(db) as client:
        response = client.get(
            "/best-ball/leaderboards/dashboard", headers={"Accept-Encoding": "gzip"}
        )

    assert response.headers["content-encoding"] == "gzip"
