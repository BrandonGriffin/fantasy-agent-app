import json
from collections.abc import Mapping
from pathlib import Path

from fastapi.testclient import TestClient
from league_db import ME, write_league, write_live_contests

from fantasy_api.best_ball import league_store
from fantasy_api.best_ball.advancement import AdvancementPlan, Finish
from fantasy_api.best_ball.leaderboard_routes import DashboardCache, season_sheet
from fantasy_api.config import Settings
from fantasy_api.main import create_app
from fantasy_api.sources.google_sheet import SheetError
from fantasy_api.sources.sheets_api import SheetAuthError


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


class FakeSeasonSheet:
    def __init__(self, error: SheetError | None = None) -> None:
        self.finishes: Mapping[str, Finish | None] | None = None
        self._error = error

    async def write(self, finishes: Mapping[str, Finish | None]) -> AdvancementPlan:
        if self._error is not None:
            raise self._error
        self.finishes = finishes
        return AdvancementPlan(
            cells={"B13": "1", "B14": "Yes"}, teams=1, advanced=1, not_final=0, not_stored=2
        )


def advancement_client(db: Path, sheet: FakeSeasonSheet) -> TestClient:
    client = league_client(db)
    client.app.dependency_overrides[season_sheet] = lambda: sheet  # type: ignore[attr-defined]
    return client


def test_marking_advancement_writes_each_final_leagues_finish(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    write_league(db, 101, [(ME, 300.0), ("user01", 290.0)], {ME: [300.0]}, weeks_total=1)
    sheet = FakeSeasonSheet()

    with advancement_client(db, sheet) as client:
        response = client.post("/best-ball/leaderboards/advancement")

    assert response.status_code == 200
    assert response.json() == {
        "teams": 1,
        "advanced": 1,
        "written": 2,
        "not_final": 0,
        "not_stored": 2,
    }
    assert sheet.finishes == {"101": Finish(place=1, advanced=True)}


def test_marking_advancement_waits_for_a_final_regular_season(tmp_path: Path) -> None:
    sheet = FakeSeasonSheet()

    with advancement_client(stored_league(tmp_path), sheet) as client:
        response = client.post("/best-ball/leaderboards/advancement")

    assert response.status_code == 409
    assert "sync once the last week" in response.json()["detail"]
    assert sheet.finishes is None


def test_marking_advancement_reports_a_sheet_error(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    write_league(db, 101, [(ME, 300.0)], {ME: [300.0]}, weeks_total=1)
    sheet = FakeSeasonSheet(SheetAuthError("share the sheet with the service account"))

    with advancement_client(db, sheet) as client:
        response = client.post("/best-ball/leaderboards/advancement")

    assert response.status_code == 502
    assert "share the sheet" in response.json()["detail"]


def test_marking_advancement_needs_the_season_sheet(tmp_path: Path) -> None:
    with league_client(stored_league(tmp_path)) as client:
        response = client.post("/best-ball/leaderboards/advancement")

    assert response.status_code == 503
    assert "GOOGLE_SHEET_SEASON_ID" in response.json()["detail"]


ROUND_TWO = 900002


def round_client(db: Path | None, groups: Mapping[int, int] | None = None) -> TestClient:
    app = create_app(
        Settings(
            _env_file=None,
            best_ball_db=db,
            draftkings_username=ME,
            draftkings_round_draft_groups={ROUND_TWO: 2} if groups is None else groups,
        )
    )
    return TestClient(app)


def stored_round(tmp_path: Path) -> Path:
    db = tmp_path / "bestball.sqlite3"
    live = [
        {
            "ContestId": 202,
            "ContestName": "Fixture Pod",
            "DraftGroupId": ROUND_TWO,
            "NumberOfEntrants": 6,
        },
        {
            "ContestId": 101,
            "ContestName": "Fixture League",
            "DraftGroupId": 1,
            "NumberOfEntrants": 12,
        },
    ]
    write_live_contests(db, live)
    leaderboard = {
        "leaderBoard": [
            {"userName": "user01", "fantasyPoints": 65.14, "rank": 1, "timeRemaining": 1079.0},
            {"userName": ME, "fantasyPoints": 50.94, "rank": 2, "timeRemaining": 1038.7},
        ]
    }
    league_store.save_responses(db, [(league_store.round_key(202), json.dumps(leaderboard))], 1)
    return db


def test_a_round_returns_a_card_per_pod(tmp_path: Path) -> None:
    with round_client(stored_round(tmp_path)) as client:
        body = client.get("/best-ball/leaderboards/round/2").json()

    [card] = body["pods"]
    assert body["round"] == 2
    assert card["contest_id"] == 202
    assert card["entrants"] == 6
    assert card["rank"] == 2
    assert card["margin"] == -14.2
    assert [team["mine"] for team in card["teams"]] == [False, True]


def test_a_round_with_no_draft_groups_is_not_found(tmp_path: Path) -> None:
    with round_client(stored_round(tmp_path)) as client:
        response = client.get("/best-ball/leaderboards/round/3")

    assert response.status_code == 404
    assert "DRAFTKINGS_ROUND_DRAFT_GROUPS" in response.json()["detail"]


def test_round_one_is_the_regular_season_dashboard(tmp_path: Path) -> None:
    with round_client(stored_round(tmp_path), {ROUND_TWO: 1}) as client:
        response = client.get("/best-ball/leaderboards/round/1")

    assert response.status_code == 422


def test_a_round_needs_the_league_database(tmp_path: Path) -> None:
    with round_client(tmp_path / "nope.sqlite3") as client:
        response = client.get("/best-ball/leaderboards/round/2")

    assert response.status_code == 503
