import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from fantasy_api.best_ball import league_store
from fantasy_api.best_ball.league_sync import LeagueSync, current_season, ensure_odds_history
from fantasy_api.best_ball.sync_cli import main
from fantasy_api.config import Settings
from fantasy_api.sources.draftkings import DraftKingsAuthError

USER_KEY = "fixture-user-key"
BEST_BALL = 900001
ROUND_TWO = 900002
POD = 202
SEASON = 2026
TEAMS = {"fixture-me": [150.0, 120.0], "user01": [140.0, 110.0], "user02": [100.0, 90.0]}


POD_LEADERBOARD = {
    "contestKey": str(POD),
    "leaderBoard": [
        {
            "entryKey": f"{user}-pod-entry",
            "userName": user,
            "fantasyPoints": points,
            "rank": rank,
            "timeRemaining": remaining,
            "maxTimeRemaining": 1200,
        }
        for rank, (user, points, remaining) in enumerate(
            [("user01", 65.14, 1079.0), ("fixture-me", 50.94, 1038.7), ("user02", 0.0, 1200.0)],
            start=1,
        )
    ],
}


class FakeDraftKings:
    """Answers the DraftKings URLs the sync uses and records every path asked for."""

    def __init__(
        self, *, finalized: int = 2, fail: set[str] | None = None, reject: bool = False
    ) -> None:
        self.finalized = finalized
        self.fail = fail or set()
        self.reject = reject
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.paths.append(path)
        if path in self.fail:
            return httpx.Response(401 if path == "/mycontests" or self.reject else 500)
        if path == "/mycontests":
            live = [
                {"ContestId": 101, "ContestName": "Fixture League", "DraftGroupId": BEST_BALL},
                {"ContestId": 101, "ContestName": "Fixture League", "DraftGroupId": BEST_BALL},
                {"ContestId": 555, "ContestName": "Not Best Ball", "DraftGroupId": 1},
                {"ContestId": POD, "ContestName": "Fixture Round 2", "DraftGroupId": ROUND_TWO},
            ]
            return httpx.Response(
                200, text=f"<script>var contests = {{ live: {json.dumps(live)} }};</script>"
            )
        if path == "/scores/v1/megacontests/101/leaderboard":
            ranked = sorted(TEAMS, key=lambda user: -sum(TEAMS[user]))
            rows = [
                {"UserName": u, "FantasyPoints": sum(TEAMS[u]), "Rank": r, "MegaContestKey": "101"}
                for r, u in enumerate(ranked, start=1)
            ]
            return httpx.Response(200, json={"Leaderboard": rows})
        if path == f"/scores/v1/contest/entered/{USER_KEY}/megacontest/101":
            return httpx.Response(
                200,
                json={
                    "FinalizedContestsCount": self.finalized,
                    "FinalizedContestsEntries": [
                        {"ContestId": 10100 + week} for week in range(self.finalized, 0, -1)
                    ],
                    "Contests": [{"ContestId": 10100 + week} for week in range(1, 5)],
                },
            )
        if path == f"/scores/v1/leaderboards/{POD}":
            return httpx.Response(200, json=POD_LEADERBOARD)
        if path.startswith("/scores/v1/leaderboards/"):
            week = int(path.rsplit("/", 1)[1]) - 10100
            rows = [
                {
                    "weekNumber": week,
                    "entryKey": f"{user}-entry",
                    "userName": user,
                    "fantasyPoints": points[week - 1],
                    "rank": rank,
                }
                for rank, (user, points) in enumerate(
                    sorted(TEAMS.items(), key=lambda item: -item[1][week - 1]), start=1
                )
            ]
            return httpx.Response(200, json={"leaderBoard": rows})
        return httpx.Response(404)

    def weekly_requests(self) -> list[str]:
        return [path for path in self.paths if path.startswith("/scores/v1/leaderboards/")]


async def run_sync(
    db: Path,
    fake: FakeDraftKings,
    *,
    refresh: bool = True,
    round_draft_groups: tuple[int, ...] = (),
) -> LeagueSync:
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
        sync = LeagueSync(
            db,
            client,
            user_key=USER_KEY,
            draft_group_ids=[BEST_BALL],
            round_draft_groups=round_draft_groups,
            pause_seconds=0,
            runs=500,
            log=lambda _: None,
        )
        await sync.run(SEASON, refresh=refresh)
        return sync


def rows(db: Path, sql: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(db)) as connection:
        return connection.execute(sql).fetchall()


@pytest.mark.anyio
async def test_a_sync_stores_the_league_its_weeks_and_odds_after_each(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    fake = FakeDraftKings()

    sync = await run_sync(db, fake)

    assert rows(
        db, "SELECT league_id, contest_name, season, league_size, advancing_spots FROM leagues"
    ) == [(101, "Fixture League", SEASON, 3, 2)]
    assert rows(
        db, "SELECT week_number, user_name, points, weekly_rank FROM weekly_scores ORDER BY 1, 4"
    ) == [
        (1, "fixture-me", 150.0, 1),
        (1, "user01", 140.0, 2),
        (1, "user02", 100.0, 3),
        (2, "fixture-me", 120.0, 1),
        (2, "user01", 110.0, 2),
        (2, "user02", 90.0, 3),
    ]
    odds = rows(db, "SELECT week_number, sum(advance_odds) FROM odds_history GROUP BY 1")
    assert [(week, round(total, 6)) for week, total in odds] == [(1, 2.0), (2, 2.0)]
    assert {key for (key,) in rows(db, "SELECT cache_key FROM dk_responses")} == {
        "live-contests",
        "league-101",
        "contests-101",
    }
    assert sync.result.leagues == 1
    assert sync.result.weeks_added == 2
    assert sync.result.odds_weeks_added == 2
    assert sync.result.requests == 5
    assert sync.result.failures == []


@pytest.mark.anyio
async def test_a_second_sync_only_fetches_weeks_it_does_not_have(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    await run_sync(db, FakeDraftKings(finalized=1))
    later = FakeDraftKings(finalized=2)

    sync = await run_sync(db, later)

    assert later.weekly_requests() == ["/scores/v1/leaderboards/10102"]
    assert sync.result.weeks_added == 1
    assert rows(db, "SELECT count(DISTINCT week_number) FROM odds_history") == [(2,)]


@pytest.mark.anyio
async def test_no_refresh_works_from_stored_responses(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    await run_sync(db, FakeDraftKings())
    offline = FakeDraftKings()

    sync = await run_sync(db, offline, refresh=False)

    assert offline.paths == []
    assert sync.result.requests == 0
    assert sync.result.weeks_added == 0


@pytest.mark.anyio
async def test_a_rejected_cookie_stops_the_sync_and_keeps_the_stored_data(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    await run_sync(db, FakeDraftKings())
    before = rows(db, "SELECT cache_key, body, fetched_at FROM dk_responses ORDER BY 1")

    with pytest.raises(DraftKingsAuthError):
        await run_sync(db, FakeDraftKings(fail={"/mycontests"}))

    assert rows(db, "SELECT cache_key, body, fetched_at FROM dk_responses ORDER BY 1") == before


@pytest.mark.anyio
async def test_a_league_that_fails_to_refresh_is_reported(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"

    sync = await run_sync(db, FakeDraftKings(fail={"/scores/v1/megacontests/101/leaderboard"}))

    assert any("league-101" in failure for failure in sync.result.failures)
    assert any("league 101" in failure for failure in sync.result.failures)


@pytest.mark.anyio
async def test_a_refresh_stores_each_round_pods_live_leaderboard(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    fake = FakeDraftKings()

    sync = await run_sync(db, fake, round_draft_groups=(ROUND_TWO,))

    [(body,)] = rows(db, f"SELECT body FROM dk_responses WHERE cache_key = 'round-{POD}'")
    assert json.loads(body) == POD_LEADERBOARD
    assert rows(db, "SELECT league_id FROM leagues") == [(101,)]
    assert f"/scores/v1/leaderboards/{POD}" in fake.paths
    assert sync.result.leagues == 1
    assert sync.result.requests == 6
    assert sync.result.failures == []


@pytest.mark.anyio
async def test_round_pods_are_skipped_without_round_draft_groups(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    fake = FakeDraftKings()

    await run_sync(db, fake)

    assert f"/scores/v1/leaderboards/{POD}" not in fake.paths
    assert rows(db, "SELECT count(*) FROM dk_responses WHERE cache_key LIKE 'round-%'") == [(0,)]


@pytest.mark.anyio
async def test_a_round_pod_that_fails_is_reported_and_the_leagues_still_sync(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bestball.sqlite3"
    fake = FakeDraftKings(fail={f"/scores/v1/leaderboards/{POD}"})

    sync = await run_sync(db, fake, round_draft_groups=(ROUND_TWO,))

    assert sync.result.failures == [f"round-{POD}: DraftKings returned HTTP 500"]
    assert sync.result.weeks_added == 2


@pytest.mark.anyio
async def test_a_round_pod_that_rejects_the_cookie_stops_the_sync(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    fake = FakeDraftKings(fail={f"/scores/v1/leaderboards/{POD}"}, reject=True)

    with pytest.raises(DraftKingsAuthError):
        await run_sync(db, fake, round_draft_groups=(ROUND_TWO,))


def test_odds_after_the_last_week_are_the_final_standings(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    league_store.create_schema(db)
    league_store.add_league(db, 101, "Fixture League", SEASON, 3, 2)
    for week in (1, 2):
        league_store.add_week(
            db,
            101,
            10100 + week,
            [
                (week, f"{user}-entry", user, points[week - 1], None)
                for user, points in TEAMS.items()
            ],
        )

    added = ensure_odds_history(db, 101, SEASON, total_weeks=2, spots=2, runs=200)

    assert added == 2
    final = dict(rows(db, "SELECT user_name, advance_odds FROM odds_history WHERE week_number = 2"))
    assert final == {"fixture-me": 1.0, "user01": 1.0, "user02": 0.0}
    assert ensure_odds_history(db, 101, SEASON, total_weeks=2, spots=2, runs=200) == 0


@pytest.mark.parametrize(
    ("today", "season"),
    [(date(2026, 11, 30), 2026), (date(2027, 1, 10), 2026), (date(2027, 3, 1), 2027)],
)
def test_january_and_february_belong_to_last_season(today: date, season: int) -> None:
    assert current_season(today) == season


def test_the_command_lists_settings_it_needs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([], Settings(_env_file=None)) == 2

    err = capsys.readouterr().err
    for name in (
        "BEST_BALL_DB",
        "DRAFTKINGS_COOKIE",
        "DRAFTKINGS_USER_KEY",
        "DRAFTKINGS_DRAFT_GROUP_IDS",
    ):
        assert name in err
