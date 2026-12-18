import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from fantasy_api.best_ball import league_store
from fantasy_api.best_ball.league_store import RoundRosterRow
from fantasy_api.best_ball.round_cli import main
from fantasy_api.best_ball.round_rosters import (
    RoundEntry,
    ownership,
    round_entries,
    sync_opponent_rosters,
    sync_round_rosters,
)
from fantasy_api.config import Settings
from fantasy_api.sources.draftkings import DraftKingsAuthError

ROUND_TWO = 900003
ROUNDS = {ROUND_TWO: 2}


def contest(contest_id: int, entry_key: int, entrants: int, group: int = ROUND_TWO) -> Any:
    return {
        "ContestId": contest_id,
        "UserContestId": entry_key,
        "DraftGroupId": group,
        "NumberOfEntrants": entrants,
    }


LIVE = [contest(201, 5001, 12), contest(202, 5002, 6), contest(101, 4001, 12, group=900001)]
ROSTERS = {
    "5001": [("Jahmyr Gibbs", 33.33), ("Najee Harris", 8.33)],
    "5002": [("Jahmyr Gibbs", 16.67), ("Sam LaPorta", 50.0)],
    "7001": [("Brock Purdy", 33.33), ("Sam LaPorta", 50.0)],
    "7002": [("Tee Higgins", 66.67)],
}


class FakeDraftKings:
    def __init__(self, *, fail: set[str] | None = None, reject: bool = False) -> None:
        self.fail = fail or set()
        self.reject = reject
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.paths.append(path)
        if path == "/mycontests":
            return httpx.Response(
                200, text=f"<script>var contests = {{ live: {json.dumps(LIVE)} }};</script>"
            )
        entry_key = path.rsplit("/", 1)[1]
        if self.reject:
            return httpx.Response(403)
        if entry_key in self.fail:
            return httpx.Response(500)
        cards = [
            {"displayName": name, "percentDrafted": percent} for name, percent in ROSTERS[entry_key]
        ]
        entry = {
            "contestKey": "x",
            "entryKey": entry_key,
            "userName": "fixture-me",
            "roster": {"scorecards": cards},
        }
        return httpx.Response(200, json={"entries": [entry]})

    def roster_requests(self) -> list[str]:
        return [path for path in self.paths if path.startswith("/scores/v2/entries/")]


async def run(db: Path, fake: FakeDraftKings) -> Any:
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
        return await sync_round_rosters(db, client, ROUNDS, log=lambda _: None)


def test_round_entries_keep_my_entry_key_and_pod_size_for_round_draft_groups() -> None:
    assert round_entries(LIVE, ROUNDS) == [
        RoundEntry(201, "5001", ROUND_TWO, 2, 12),
        RoundEntry(202, "5002", ROUND_TWO, 2, 6),
    ]


@pytest.mark.anyio
async def test_a_sync_stores_each_round_roster_with_its_pod_size(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    fake = FakeDraftKings()

    result = await run(db, fake)

    assert sorted(fake.roster_requests()) == [
        f"/scores/v2/entries/{ROUND_TWO}/5001",
        f"/scores/v2/entries/{ROUND_TWO}/5002",
    ]
    assert league_store.round_rosters(db, 2) == [
        RoundRosterRow(201, 12, "Jahmyr Gibbs", 33.33),
        RoundRosterRow(201, 12, "Najee Harris", 8.33),
        RoundRosterRow(202, 6, "Jahmyr Gibbs", 16.67),
        RoundRosterRow(202, 6, "Sam LaPorta", 50.0),
    ]
    assert (result.entries, result.already_stored, result.fetched) == (2, 0, 2)
    assert league_store.stored_response(db, league_store.LIVE_CONTESTS_KEY) is None


@pytest.mark.anyio
async def test_a_second_sync_only_fetches_rosters_it_does_not_have(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    await run(db, FakeDraftKings(fail={"5002"}))
    fake = FakeDraftKings()

    result = await run(db, fake)

    assert fake.roster_requests() == [f"/scores/v2/entries/{ROUND_TWO}/5002"]
    assert (result.already_stored, result.fetched) == (1, 1)


@pytest.mark.anyio
async def test_a_failed_roster_is_reported_and_the_rest_are_kept(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"

    result = await run(db, FakeDraftKings(fail={"5001"}))

    assert result.failures == ["contest 201: DraftKings returned HTTP 500"]
    assert {row.contest_id for row in league_store.round_rosters(db, 2)} == {202}


@pytest.mark.anyio
async def test_a_rejected_cookie_stops_the_roster_sync(tmp_path: Path) -> None:
    with pytest.raises(DraftKingsAuthError):
        await run(tmp_path / "bestball.sqlite3", FakeDraftKings(reject=True))


def store_pods(db: Path, *, with_leaderboard: bool = True) -> None:
    league_store.create_schema(db)
    league_store.save_responses(db, [(league_store.LIVE_CONTESTS_KEY, json.dumps(LIVE))], 1)
    if not with_leaderboard:
        return
    rows = [
        {"userName": "user01", "entryKey": 7001, "fantasyPoints": 77.38, "rank": 1},
        {"userName": "fixture-me", "entryKey": 5002, "fantasyPoints": 50.0, "rank": 2},
        {"userName": "user02", "entryKey": 7002, "fantasyPoints": 20.0, "rank": 3},
    ]
    league_store.save_responses(
        db, [(league_store.round_key(202), json.dumps({"leaderBoard": rows}))], 1
    )


async def run_opponents(db: Path, fake: FakeDraftKings) -> Any:
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
        return await sync_opponent_rosters(db, client, ROUNDS, "fixture-me", log=lambda _: None)


@pytest.mark.anyio
async def test_an_opponent_sync_stores_every_other_teams_roster_in_my_pods(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bestball.sqlite3"
    store_pods(db)
    fake = FakeDraftKings()

    result = await run_opponents(db, fake)

    assert sorted(fake.paths) == [
        f"/scores/v2/entries/{ROUND_TWO}/7001",
        f"/scores/v2/entries/{ROUND_TWO}/7002",
    ]
    assert league_store.opponent_rosters(db, 2) == [
        league_store.OpponentRosterRow(202, "7001", "user01", "Brock Purdy", 33.33),
        league_store.OpponentRosterRow(202, "7001", "user01", "Sam LaPorta", 50.0),
        league_store.OpponentRosterRow(202, "7002", "user02", "Tee Higgins", 66.67),
    ]
    assert (result.entries, result.already_stored, result.fetched) == (2, 0, 2)
    assert league_store.round_rosters(db, 2) == []


@pytest.mark.anyio
async def test_a_second_opponent_sync_only_fetches_rosters_it_does_not_have(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bestball.sqlite3"
    store_pods(db)
    first = await run_opponents(db, FakeDraftKings(fail={"7002"}))
    fake = FakeDraftKings()

    result = await run_opponents(db, fake)

    assert first.failures == ["contest 202 entry 7002: DraftKings returned HTTP 500"]
    assert fake.paths == [f"/scores/v2/entries/{ROUND_TWO}/7002"]
    assert (result.already_stored, result.fetched) == (1, 1)


@pytest.mark.anyio
async def test_pods_without_a_stored_leaderboard_have_no_opponents_to_fetch(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bestball.sqlite3"
    store_pods(db, with_leaderboard=False)
    fake = FakeDraftKings()

    result = await run_opponents(db, fake)

    assert fake.paths == []
    assert result.entries == 0
    assert result.pods_without_standings == 2


@pytest.mark.anyio
async def test_a_rejected_cookie_stops_the_opponent_sync(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    store_pods(db)

    with pytest.raises(DraftKingsAuthError):
        await run_opponents(db, FakeDraftKings(reject=True))


def test_ownership_counts_opponents_by_each_pods_size() -> None:
    rows = [
        RoundRosterRow(201, 12, "Jahmyr Gibbs", 33.33),
        RoundRosterRow(201, 12, "Najee Harris", 8.33),
        RoundRosterRow(202, 6, "Jahmyr Gibbs", 16.67),
        RoundRosterRow(202, 6, "Sam LaPorta", 50.0),
    ]

    by_name = {player.name: player for player in ownership(rows)}

    gibbs = by_name["Jahmyr Gibbs"]
    assert (gibbs.my_teams, gibbs.field_teams, gibbs.field_slots) == (2, 3, 16)
    assert gibbs.my_share == 1.0
    assert gibbs.field_share == pytest.approx(3 / 16)
    laporta = by_name["Sam LaPorta"]
    assert (laporta.my_teams, laporta.field_teams, laporta.field_slots) == (1, 2, 5)
    assert laporta.edge == pytest.approx(0.5 - 0.4)
    harris = by_name["Najee Harris"]
    assert (harris.field_teams, harris.field_slots, harris.edge) == (0, 11, 0.5)


def test_ownership_lists_the_biggest_overweight_first() -> None:
    rows = [
        RoundRosterRow(201, 12, "Common", 100.0),
        RoundRosterRow(201, 12, "Mine Alone", 8.33),
    ]

    assert [player.name for player in ownership(rows)] == ["Mine Alone", "Common"]


def test_the_command_reports_from_stored_rosters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "bestball.sqlite3"
    league_store.create_schema(db)
    league_store.save_round_roster(db, 202, "5002", 2, 6, [("Sam LaPorta", 50.0)])

    code = main(["--no-fetch"], Settings(_env_file=None, best_ball_db=db))

    out = capsys.readouterr().out
    assert code == 0
    assert "round 2: 1 of my teams, 5 opponents in their pods" in out
    assert "Sam LaPorta" in out


def test_the_command_needs_my_username_to_fetch_opponents(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings(
        _env_file=None,
        best_ball_db=tmp_path / "b.sqlite3",
        draftkings_cookie="fixture-cookie",
        draftkings_round_draft_groups=ROUNDS,
    )

    code = main(["--opponents"], settings)

    assert code == 2
    assert "DRAFTKINGS_USERNAME" in capsys.readouterr().err


def test_the_command_reports_stored_opponent_rosters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "bestball.sqlite3"
    league_store.create_schema(db)
    league_store.save_opponent_roster(db, 202, "7001", 2, "user01", [("Brock Purdy", 33.33)])
    league_store.save_opponent_roster(db, 202, "7002", 2, "user02", [("Tee Higgins", 66.67)])

    code = main(["--no-fetch"], Settings(_env_file=None, best_ball_db=db))

    assert code == 0
    assert "2 opponent rosters stored" in capsys.readouterr().out


def test_the_command_lists_settings_it_needs_to_fetch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main([], Settings(_env_file=None, best_ball_db=tmp_path / "b.sqlite3"))

    assert code == 2
    assert "DRAFTKINGS_COOKIE, DRAFTKINGS_ROUND_DRAFT_GROUPS" in capsys.readouterr().err
