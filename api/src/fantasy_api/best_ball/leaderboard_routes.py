import asyncio
from collections.abc import Awaitable, Sequence
from datetime import date
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from fantasy_api.best_ball import drafters, league_store, underdog_store
from fantasy_api.best_ball.advance_odds import SIMULATIONS
from fantasy_api.best_ball.advancement import (
    AdvancementWriter,
    advancement_writer,
    regular_season_finishes,
)
from fantasy_api.best_ball.leaderboard_dashboard import LeaderboardDashboard, build_dashboard
from fantasy_api.best_ball.league_sync import Log, SyncResult
from fantasy_api.best_ball.round_board import RoundBoard, build_round_board
from fantasy_api.best_ball.routes import get_settings
from fantasy_api.best_ball.sync_cli import missing_settings, sync
from fantasy_api.best_ball.sync_job import Runner, SyncJob, SyncStatus
from fantasy_api.best_ball.underdog import parse_capture
from fantasy_api.best_ball.underdog_board import UnderdogBoard, build_board
from fantasy_api.config import Settings
from fantasy_api.sources.google_sheet import SheetError

router = APIRouter(prefix="/best-ball/leaderboards", tags=["best-ball"])

DashboardKey = tuple[tuple[int, int, int], str, tuple[str, ...]]


class DashboardCache:
    """The latest dashboard, rebuilt only when the stored data changes (a refresh or a sync)."""

    def __init__(self, runs: int = SIMULATIONS) -> None:
        self._runs = runs
        self._entry: tuple[DashboardKey, LeaderboardDashboard] | None = None
        self._lock = asyncio.Lock()

    async def get(self, path: Path, username: str, watched: Sequence[str]) -> LeaderboardDashboard:
        key = (await asyncio.to_thread(league_store.signature, path), username, tuple(watched))
        async with self._lock:
            if self._entry is not None and self._entry[0] == key:
                return self._entry[1]
            dashboard = await asyncio.to_thread(self._build, path, username, watched)
            self._entry = (key, dashboard)
            return dashboard

    def _build(self, path: Path, username: str, watched: Sequence[str]) -> LeaderboardDashboard:
        season = league_store.load_season(path, username)
        if season is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                "No leagues stored yet: run the sync script to fill BEST_BALL_DB",
            )
        return build_dashboard(season, username, watched, runs=self._runs)


class TopWeekScore(BaseModel):
    model_config = ConfigDict(frozen=True)

    username: str
    points: float
    week: int
    weekly_rank: int | None
    league_id: int
    contest_name: str
    league_size: int | None
    mine: bool


class TopWeeksResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    scores: list[TopWeekScore]


class AdvancementResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    teams: int
    advanced: int
    written: int
    not_final: int
    not_stored: int


class UnderdogPaste(BaseModel):
    text: str = Field(min_length=1, max_length=50_000_000)


class DraftersImport(BaseModel):
    model_config = ConfigDict(frozen=True)

    teams: int
    unrecognized: int


class UnderdogImport(BaseModel):
    model_config = ConfigDict(frozen=True)

    tournaments: int
    teams: int
    pods: int
    unrecognized: int


def dashboard_cache(request: Request) -> DashboardCache:
    cache: DashboardCache = request.app.state.leaderboard_dashboard
    return cache


def _league_db(settings: Settings) -> Path:
    if settings.best_ball_db is None or not settings.best_ball_db.is_file():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "No best-ball league data: set BEST_BALL_DB to the league database",
        )
    return settings.best_ball_db


def _username(settings: Settings) -> str:
    if settings.draftkings_username is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "DraftKings is not configured: set DRAFTKINGS_USERNAME",
        )
    return settings.draftkings_username


@router.get("/dashboard")
async def dashboard(
    settings: Annotated[Settings, Depends(get_settings)],
    cache: Annotated[DashboardCache, Depends(dashboard_cache)],
) -> LeaderboardDashboard:
    """A card for every regular-season league, read from the stored data. Never calls DraftKings."""
    return await cache.get(
        _league_db(settings), _username(settings), settings.draftkings_watched_usernames
    )


@router.get("/top-weeks")
async def top_weeks(
    settings: Annotated[Settings, Depends(get_settings)],
    contest: Annotated[str | None, Query(description="Only this tournament's leagues.")] = None,
    mine: Annotated[bool, Query(description="Only my teams' weeks.")] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> TopWeeksResponse:
    """The best single weeks this season, across every team in every stored league."""
    path = _league_db(settings)
    username = _username(settings)
    rows = await asyncio.to_thread(
        league_store.top_weeks,
        path,
        limit=limit,
        contest_name=contest,
        username=username if mine else None,
    )
    return TopWeeksResponse(
        scores=[
            TopWeekScore(
                username=row.username,
                points=row.points,
                week=row.week,
                weekly_rank=row.weekly_rank,
                league_id=row.league_id,
                contest_name=row.contest_name,
                league_size=row.league_size,
                mine=row.username == username,
            )
            for row in rows
        ]
    )


@router.get("/round/{round_number}")
async def round_board(
    settings: Annotated[Settings, Depends(get_settings)],
    round_number: Annotated[
        int, PathParam(ge=2, description="A playoff round; 1 is the dashboard.")
    ],
) -> RoundBoard:
    """A card for every pod of a playoff round, from the stored data. Never calls DraftKings."""
    groups = [
        group
        for group, number in settings.draftkings_round_draft_groups.items()
        if number == round_number
    ]
    if not groups:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No draft groups for round {round_number}: add them to DRAFTKINGS_ROUND_DRAFT_GROUPS",
        )
    path = _league_db(settings)
    username = _username(settings)
    pods = await asyncio.to_thread(league_store.load_round, path, groups)
    return build_round_board(round_number, pods, username)


def sync_job(request: Request) -> SyncJob:
    job: SyncJob | None = getattr(request.app.state, "league_sync", None)
    if job is None:
        job = request.app.state.league_sync = SyncJob()
    return job


def sync_runner(settings: Annotated[Settings, Depends(get_settings)]) -> Runner:
    missing = missing_settings(settings)
    if missing:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, f"Can't sync yet: set {', '.join(missing)}"
        )

    def run(log: Log) -> Awaitable[SyncResult]:
        return sync(settings, refresh=True, today=date.today(), log=log)

    return run


@router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
async def start_sync(
    job: Annotated[SyncJob, Depends(sync_job)],
    runner: Annotated[Runner, Depends(sync_runner)],
) -> SyncStatus:
    """Start the full sync from DraftKings in the background. The only route here that calls DK."""
    return job.start(runner)


@router.get("/sync")
async def sync_status(job: Annotated[SyncJob, Depends(sync_job)]) -> SyncStatus:
    return job.status


def season_sheet(settings: Annotated[Settings, Depends(get_settings)]) -> AdvancementWriter:
    writer = advancement_writer(settings)
    if writer is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The season sheet is not configured: set GOOGLE_SHEET_SEASON_ID and"
            " GOOGLE_SERVICE_ACCOUNT_FILE",
        )
    return writer


@router.post("/advancement")
async def mark_advancement(
    settings: Annotated[Settings, Depends(get_settings)],
    writer: Annotated[AdvancementWriter, Depends(season_sheet)],
) -> AdvancementResult:
    """Write each DraftKings team's regular-season place and whether it advanced to the season
    sheet, from the stored standings. Never calls DraftKings: sync first."""
    path = _league_db(settings)
    username = _username(settings)
    season = await asyncio.to_thread(league_store.load_season, path, username)
    finishes = regular_season_finishes(season, username) if season else {}
    if not any(finish is not None for finish in finishes.values()):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "No league's regular season is final yet: sync once the last week's games are done",
        )
    try:
        plan = await writer.write(finishes)
    except SheetError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err)) from err
    return AdvancementResult(
        teams=plan.teams,
        advanced=plan.advanced,
        written=len(plan.cells),
        not_final=plan.not_final,
        not_stored=plan.not_stored,
    )


@router.post("/underdog")
async def import_underdog(
    paste: UnderdogPaste, settings: Annotated[Settings, Depends(get_settings)]
) -> UnderdogImport:
    """Store Underdog response bodies the user copied from their own browser. Never calls
    Underdog."""
    path = _league_db(settings)
    try:
        capture = parse_capture(paste.text)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    except (KeyError, TypeError, AttributeError) as err:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Part of the pasted text isn't a complete Underdog response: copy the whole body",
        ) from err
    if not (capture.rounds or capture.teams or capture.pods):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Nothing pasted looks like an Underdog tournament rounds, drafts or draft response",
        )
    await asyncio.to_thread(underdog_store.save_capture, path, capture)
    return UnderdogImport(
        tournaments=len(capture.rounds),
        teams=len(capture.teams),
        pods=len(capture.pods),
        unrecognized=capture.unrecognized,
    )


@router.get("/underdog")
async def underdog_board(settings: Annotated[Settings, Depends(get_settings)]) -> UnderdogBoard:
    """Every pasted Underdog team, grouped by tournament."""
    stored = await asyncio.to_thread(underdog_store.load, _league_db(settings))
    return build_board(stored)


@router.post("/drafters")
async def import_drafters(
    paste: UnderdogPaste, settings: Annotated[Settings, Depends(get_settings)]
) -> DraftersImport:
    """Store Drafters contest lists the user copied from their own browser. Never calls
    Drafters."""
    path = _league_db(settings)
    try:
        capture = drafters.parse_capture(paste.text)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    except (KeyError, TypeError, AttributeError) as err:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Part of the pasted text isn't a complete Drafters response: copy the whole body",
        ) from err
    if not capture.entries:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Nothing pasted looks like a Drafters contests response",
        )
    await asyncio.to_thread(drafters.save_capture, path, capture)
    return DraftersImport(teams=len(capture.entries), unrecognized=capture.unrecognized)


@router.get("/drafters")
async def drafters_board(
    settings: Annotated[Settings, Depends(get_settings)],
) -> drafters.DraftersBoard:
    """Every pasted Drafters team; a paid place counts as advancing."""
    return await asyncio.to_thread(drafters.load_board, _league_db(settings))
