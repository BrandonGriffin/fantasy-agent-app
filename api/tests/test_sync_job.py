import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fantasy_api.best_ball.leaderboard_routes import sync_job, sync_runner
from fantasy_api.best_ball.league_sync import Log, SyncResult
from fantasy_api.best_ball.sync_job import SyncJob
from fantasy_api.config import Settings
from fantasy_api.main import create_app
from fantasy_api.sources.draftkings import DraftKingsAuthError

RESULT = SyncResult(leagues=473, requests=1420, weeks_added=473, odds_weeks_added=473)


async def finished(log: Log) -> SyncResult:
    log("syncing 473 leagues for the 2026 season\n")
    return RESULT


@pytest.mark.anyio
async def test_a_sync_runs_in_the_background_and_reports_what_it_stored() -> None:
    job = SyncJob()

    started = job.start(finished)
    await job.wait()

    assert started.state == "running"
    assert started.started_at is not None
    status = job.status
    assert status.state == "done"
    assert status.finished_at is not None
    assert (status.leagues, status.weeks_added, status.requests) == (473, 473, 1420)
    assert status.message == "473 new weeks stored across 473 leagues"


@pytest.mark.anyio
async def test_progress_lines_show_while_it_runs() -> None:
    job = SyncJob()
    release = asyncio.Event()

    async def slow(log: Log) -> SyncResult:
        log("  Fixture League (101): 1 new weeks")
        await release.wait()
        return RESULT

    job.start(slow)
    await asyncio.sleep(0)

    assert job.status.state == "running"
    assert job.status.message == "Fixture League (101): 1 new weeks"
    release.set()
    await job.wait()


@pytest.mark.anyio
async def test_starting_again_while_running_does_not_start_a_second_sync() -> None:
    job = SyncJob()
    release = asyncio.Event()
    runs = 0

    async def counted(log: Log) -> SyncResult:
        nonlocal runs
        runs += 1
        await release.wait()
        return RESULT

    first = job.start(counted)
    second = job.start(counted)
    release.set()
    await job.wait()

    assert second == first
    assert runs == 1


@pytest.mark.anyio
async def test_a_rejected_cookie_fails_with_what_to_do() -> None:
    job = SyncJob()

    async def rejected(log: Log) -> SyncResult:
        raise DraftKingsAuthError("DraftKings rejected the session cookie (HTTP 401)")

    job.start(rejected)
    await job.wait()

    assert job.status.state == "failed"
    assert job.status.message is not None
    assert "DRAFTKINGS_COOKIE" in job.status.message


@pytest.mark.anyio
async def test_an_unexpected_error_fails_the_sync() -> None:
    job = SyncJob()

    async def broken(log: Log) -> SyncResult:
        raise RuntimeError("disk full")

    job.start(broken)
    await job.wait()

    assert job.status.state == "failed"
    assert job.status.message == "The sync stopped: disk full"


def test_the_sync_route_starts_it_and_the_status_route_follows_it() -> None:
    app = create_app(Settings(_env_file=None))
    job = SyncJob()
    app.dependency_overrides[sync_job] = lambda: job
    app.dependency_overrides[sync_runner] = lambda: finished

    with TestClient(app) as client:
        idle = client.get("/best-ball/leaderboards/sync").json()
        started = client.post("/best-ball/leaderboards/sync")
        client.portal.call(job.wait)  # type: ignore[union-attr]
        done = client.get("/best-ball/leaderboards/sync").json()

    assert idle["state"] == "idle"
    assert started.status_code == 202
    assert started.json()["state"] == "running"
    assert done["state"] == "done"
    assert done["weeks_added"] == 473


def test_the_sync_route_says_which_settings_are_missing(tmp_path: Path) -> None:
    app = create_app(Settings(_env_file=None, best_ball_db=tmp_path / "bestball.sqlite3"))

    with TestClient(app) as client:
        response = client.post("/best-ball/leaderboards/sync")

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert "DRAFTKINGS_COOKIE" in detail
    assert "BEST_BALL_DB" not in detail
