from collections.abc import AsyncIterator, Callable
from datetime import date
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from fantasy_api.best_ball.models import DraftedTeam, DraftSpeed, LiveDraft, Platform, SheetFill
from fantasy_api.best_ball.playoff import PlayoffSheet
from fantasy_api.best_ball.routes import draftkings_http, optional_playoff_sheet, sheet_filler
from fantasy_api.cache import RefreshableCache
from fantasy_api.config import Settings
from fantasy_api.main import create_app
from fantasy_api.sources.google_sheet import ParsedTeams

FIXTURES = Path(__file__).parent / "fixtures"

LEADERBOARD_FIXTURES = {
    "100000001": "draftkings_leaderboard_12.json",
    "100000002": "draftkings_leaderboard_6.json",
}

Handler = Callable[[httpx.Request], httpx.Response]


def load_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def draftkings_settings() -> Settings:
    return Settings(
        _env_file=None,
        draftkings_cookie="session=abc",
        draftkings_draft_group_ids=[900001, 900002],
    )


def fake_draftkings(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/mycontests":
        return httpx.Response(200, text=load_fixture("draftkings_mycontests.html"))

    contest_id = request.url.path.split("/")[-2]
    return httpx.Response(200, text=load_fixture(LEADERBOARD_FIXTURES[contest_id]))


def client_with_draftkings(handler: Handler) -> TestClient:
    app = create_app(draftkings_settings())

    async def mock_draftkings_http() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            yield client

    app.dependency_overrides[draftkings_http] = mock_draftkings_http
    return TestClient(app)


def test_leaderboards_returns_each_best_ball_contest() -> None:
    with client_with_draftkings(fake_draftkings) as client:
        response = client.get("/best-ball/leaderboards")

    assert response.status_code == 200
    body = response.json()
    assert [board["contest_id"] for board in body["leaderboards"]] == ["100000001", "100000002"]
    assert [len(board["entries"]) for board in body["leaderboards"]] == [12, 6]
    assert body["leaderboards"][0]["entries"][5] == {
        "rank": 6,
        "username": "fixture-me",
        "points": 1313.88,
    }
    assert body["failed"] == {}


def test_leaderboards_lists_contests_that_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "100000002" in request.url.path:
            return httpx.Response(503)
        return fake_draftkings(request)

    with client_with_draftkings(handler) as client:
        body = client.get("/best-ball/leaderboards").json()

    assert [board["contest_id"] for board in body["leaderboards"]] == ["100000001"]
    assert body["failed"] == {"100000002": "DraftKings returned HTTP 503"}


def test_leaderboards_reads_saved_responses_by_default(saved_draftkings_db: Path) -> None:
    settings = Settings(
        _env_file=None,
        draftkings_replay_db=saved_draftkings_db,
        draftkings_draft_group_ids=[900001, 900002],
    )

    with TestClient(create_app(settings)) as client:
        response = client.get("/best-ball/leaderboards")

    assert response.status_code == 200
    body = response.json()
    assert [board["contest_id"] for board in body["leaderboards"]] == ["100000001", "100000002"]


def test_leaderboards_needs_saved_responses_by_default(client: TestClient) -> None:
    response = client.get("/best-ball/leaderboards")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "No saved DraftKings data: set DRAFTKINGS_REPLAY_DB, or pass live=true"
    }


def test_live_leaderboards_need_a_draftkings_cookie(saved_draftkings_db: Path) -> None:
    settings = Settings(_env_file=None, draftkings_replay_db=saved_draftkings_db)

    with TestClient(create_app(settings)) as client:
        response = client.get("/best-ball/leaderboards", params={"live": True})

    assert response.status_code == 503
    assert response.json() == {"detail": "DraftKings is not configured: set DRAFTKINGS_COOKIE"}


def test_leaderboards_reports_a_rejected_cookie() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<!DOCTYPE html><html><title>Log In</title></html>")

    with client_with_draftkings(handler) as client:
        response = client.get("/best-ball/leaderboards")

    assert response.status_code == 502
    assert "session cookie has probably expired" in response.json()["detail"]


def test_leaderboards_reports_draftkings_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with client_with_draftkings(handler) as client:
        response = client.get("/best-ball/leaderboards")

    assert response.status_code == 502
    assert response.json() == {"detail": "DraftKings returned HTTP 500"}


def live_draft_settings(username: str | None = "fixture-me") -> Settings:
    return Settings(_env_file=None, draftkings_cookie="session=abc", draftkings_username=username)


def fake_draft_room(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/mycontests":
        return httpx.Response(200, text=load_fixture("draftkings_mycontests.html"))
    if request.url.path == "/contests/v1/users/fixture-me":
        return httpx.Response(200, text=load_fixture("draftkings_user_contests.json"))
    if request.url.path == "/drafts/v1/100000101/entries/200000101/draftStatus":
        return httpx.Response(200, text=load_fixture("draftkings_draft_status.json"))
    return httpx.Response(404)


def client_with_draft_room(
    handler: Handler,
    settings: Settings,
    sheet: RefreshableCache[PlayoffSheet] | None = None,
) -> TestClient:
    app = create_app(settings)
    if sheet is not None:
        app.dependency_overrides[optional_playoff_sheet] = lambda: sheet

    async def mock_draftkings_http() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            yield client

    app.dependency_overrides[draftkings_http] = mock_draftkings_http
    return TestClient(app)


def test_live_draft_finds_the_entry_and_returns_the_picks() -> None:
    with client_with_draft_room(fake_draft_room, live_draft_settings()) as client:
        response = client.get("/best-ball/drafts/100000101")

    assert response.status_code == 200
    body = response.json()
    assert body["contest_key"] == "100000101"
    assert body["entry_key"] == "200000101"
    assert body["draft"]["state"] == "InProgress"
    assert body["draft"]["next_pick_deadline"] == "2026-12-01T20:04:30Z"
    assert len(body["draft"]["picks"]) == 5
    assert body["draft"]["picks"][0] == {
        "overall": 1,
        "round": 1,
        "name": "Christian McCaffrey",
        "nfl_team": "SF",
        "drafter": "fixture-me",
        "mine": True,
    }


def test_live_draft_skips_the_entry_lookup_when_given_the_entry() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return fake_draft_room(request)

    with client_with_draft_room(handler, live_draft_settings()) as client:
        response = client.get("/best-ball/drafts/100000101", params={"entry": "200000101"})

    assert response.status_code == 200
    assert paths == ["/drafts/v1/100000101/entries/200000101/draftStatus"]


def test_live_draft_reports_a_contest_without_an_entry() -> None:
    with client_with_draft_room(fake_draft_room, live_draft_settings()) as client:
        response = client.get("/best-ball/drafts/100000999")

    assert response.status_code == 404
    assert response.json() == {"detail": "No DraftKings entry in contest 100000999"}


def test_live_draft_needs_a_username_to_find_the_entry() -> None:
    with client_with_draft_room(fake_draft_room, live_draft_settings(None)) as client:
        response = client.get("/best-ball/drafts/100000101")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "DraftKings username is not configured: set DRAFTKINGS_USERNAME"
    }


def test_live_draft_rejects_keys_that_are_not_numbers() -> None:
    with client_with_draft_room(fake_draft_room, live_draft_settings()) as client:
        responses = [
            client.get("/best-ball/drafts/abc"),
            client.get("/best-ball/drafts/100000101", params={"entry": "../x"}),
        ]

    assert [response.status_code for response in responses] == [422, 422]


def test_live_draft_reports_draftkings_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with client_with_draft_room(handler, live_draft_settings()) as client:
        response = client.get("/best-ball/drafts/100000101", params={"entry": "200000101"})

    assert response.status_code == 502
    assert response.json() == {"detail": "DraftKings returned HTTP 500"}


def sheet_with_league(league_id: str) -> RefreshableCache[PlayoffSheet]:
    team = DraftedTeam(
        platform=Platform.DRAFTKINGS,
        league_id=league_id,
        league_type="Playoff",
        league_name="Example Pod",
        entry_fee_cents=300,
        draft_speed="Fast",
        draft_date=date(2026, 12, 1),
        draft_pick=1,
        draft_url=f"https://www.draftkings.com/draft/snake/{league_id}",
        picks=[],
    )

    async def load() -> PlayoffSheet:
        return PlayoffSheet(rosters=ParsedTeams(teams=[team], skipped=[]), players={})

    return RefreshableCache(load)


def test_my_drafts_lists_drafts_missing_from_the_sheet_first() -> None:
    client = client_with_draft_room(
        fake_draft_room, live_draft_settings(), sheet_with_league("100000101")
    )

    with client:
        response = client.get("/best-ball/drafts")

    assert response.status_code == 200
    assert response.json() == {
        "drafts": [
            {
                "contest_key": "100000102",
                "entry_key": "200000102",
                "tournament_name": None,
                "entry_fee": None,
                "draft_group_id": 900003,
                "in_sheet": False,
                "state": None,
            },
            {
                "contest_key": "100000101",
                "entry_key": "200000101",
                "tournament_name": (
                    "NFL Best Ball Playoffs $5K Fixture Cup [20 Entry Max] (Tournament)"
                ),
                "entry_fee": 3.0,
                "draft_group_id": 900003,
                "in_sheet": True,
                "state": None,
            },
        ]
    }


def test_my_drafts_still_lists_drafts_when_my_contests_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/mycontests":
            return httpx.Response(500)
        return fake_draft_room(request)

    with client_with_draft_room(handler, live_draft_settings()) as client:
        response = client.get("/best-ball/drafts")

    assert response.status_code == 200
    drafts = response.json()["drafts"]
    assert [draft["contest_key"] for draft in drafts] == ["100000101", "100000102"]
    assert {draft["tournament_name"] for draft in drafts} == {None}
    assert {draft["entry_fee"] for draft in drafts} == {None}


def test_my_drafts_marks_nothing_in_the_sheet_when_it_is_not_configured() -> None:
    with client_with_draft_room(fake_draft_room, live_draft_settings()) as client:
        body = client.get("/best-ball/drafts").json()

    assert [draft["in_sheet"] for draft in body["drafts"]] == [False, False]


def test_my_drafts_reports_the_state_each_draft_had_when_last_loaded() -> None:
    with client_with_draft_room(fake_draft_room, live_draft_settings()) as client:
        client.get("/best-ball/drafts/100000101", params={"entry": "200000101"})
        body = client.get("/best-ball/drafts").json()

    assert {d["contest_key"]: d["state"] for d in body["drafts"]} == {
        "100000101": "InProgress",
        "100000102": None,
    }


def test_my_drafts_needs_a_username() -> None:
    with client_with_draft_room(fake_draft_room, live_draft_settings(None)) as client:
        response = client.get("/best-ball/drafts")

    assert response.status_code == 503
    assert response.json() == {
        "detail": "DraftKings username is not configured: set DRAFTKINGS_USERNAME"
    }


def test_my_drafts_reports_draftkings_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with client_with_draft_room(handler, live_draft_settings()) as client:
        response = client.get("/best-ball/drafts")

    assert response.status_code == 502


def test_loading_a_live_draft_records_its_ownership() -> None:
    app = create_app(live_draft_settings())

    async def mock_draftkings_http() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_draft_room)) as client:
            yield client

    app.dependency_overrides[draftkings_http] = mock_draftkings_http
    with TestClient(app) as client:
        client.get("/best-ball/drafts/100000101", params={"entry": "200000101"})

    snapshot = app.state.draft_store.latest_ownership()
    assert snapshot.contest_key == "100000101"
    assert snapshot.by_name["Brock Bowers"] == 90


class FakeFiller:
    def __init__(self, fill: SheetFill) -> None:
        self.result = fill
        self.calls: list[tuple[str, LiveDraft, str | None, float | None]] = []
        self.speeds: list[tuple[str, DraftSpeed]] = []

    async def fill(
        self,
        contest_key: str,
        draft: LiveDraft,
        league_name: str | None,
        entry_fee: float | None = None,
    ) -> SheetFill:
        self.calls.append((contest_key, draft, league_name, entry_fee))
        return self.result

    async def set_speed(self, contest_key: str, speed: DraftSpeed) -> SheetFill:
        self.speeds.append((contest_key, speed))
        return self.result


class CountingSheet(RefreshableCache[PlayoffSheet]):
    def __init__(self) -> None:
        self.refreshes = 0

        async def load() -> PlayoffSheet:
            self.refreshes += 1
            return PlayoffSheet(rosters=ParsedTeams(teams=[], skipped=[]), players={})

        super().__init__(load)


def client_with_filler(filler: FakeFiller, sheet: CountingSheet | None = None) -> TestClient:
    client = client_with_draft_room(fake_draft_room, live_draft_settings(), sheet)
    client.app.dependency_overrides[sheet_filler] = lambda: filler  # type: ignore[attr-defined]
    return client


def test_loading_a_live_draft_fills_my_picks_into_the_sheet() -> None:
    filler = FakeFiller(SheetFill(sheet_row=22, written=3, error=None))
    sheet = CountingSheet()

    with client_with_filler(filler, sheet) as client:
        response = client.get(
            "/best-ball/drafts/100000101",
            params={"entry": "200000101", "live": "true", "name": "PO $3 [20]", "fee": "3"},
        )

    assert response.json()["sheet"] == {
        "sheet_row": 22,
        "written": 3,
        "error": None,
        "draft_speed": None,
    }
    [(contest_key, draft, league_name, entry_fee)] = filler.calls
    assert contest_key == "100000101"
    assert [p.name for p in draft.picks if p.mine] == ["Christian McCaffrey"]
    assert league_name == "PO $3 [20]"
    assert entry_fee == 3.0
    assert sheet.refreshes == 1


def test_marking_a_draft_fast_or_slow_writes_its_speed() -> None:
    filler = FakeFiller(SheetFill(sheet_row=22, written=1, error=None, draft_speed="Slow"))

    with client_with_filler(filler) as client:
        response = client.put("/best-ball/drafts/100000101/speed", json={"speed": "Slow"})

    assert response.status_code == 200
    assert response.json()["draft_speed"] == "Slow"
    assert filler.speeds == [("100000101", DraftSpeed.SLOW)]


def test_a_draft_speed_must_be_fast_or_slow() -> None:
    filler = FakeFiller(SheetFill(sheet_row=22, written=1, error=None))

    with client_with_filler(filler) as client:
        response = client.put("/best-ball/drafts/100000101/speed", json={"speed": "Medium"})

    assert response.status_code == 422
    assert filler.speeds == []


def test_saved_drafts_never_write_to_the_sheet() -> None:
    filler = FakeFiller(SheetFill(sheet_row=22, written=3, error=None))

    with client_with_filler(filler) as client:
        response = client.get("/best-ball/drafts/100000101", params={"entry": "200000101"})

    assert response.json()["sheet"] is None
    assert filler.calls == []


def test_the_sheet_is_not_reread_when_nothing_was_written() -> None:
    filler = FakeFiller(SheetFill(sheet_row=22, written=0, error=None))
    sheet = CountingSheet()

    with client_with_filler(filler, sheet) as client:
        client.get("/best-ball/drafts/100000101", params={"entry": "200000101", "live": "true"})

    assert sheet.refreshes == 0


def test_a_sheet_write_error_still_returns_the_draft() -> None:
    filler = FakeFiller(SheetFill(sheet_row=None, written=0, error="share it as Editor"))

    with client_with_filler(filler) as client:
        response = client.get(
            "/best-ball/drafts/100000101", params={"entry": "200000101", "live": "true"}
        )

    assert response.status_code == 200
    assert response.json()["sheet"]["error"] == "share it as Editor"
