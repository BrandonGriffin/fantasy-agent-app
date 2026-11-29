from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from fantasy_api.best_ball import combos
from fantasy_api.best_ball.models import LeaderboardsResponse
from fantasy_api.best_ball.playoff import PlayoffCombosResponse, PlayoffSheet, PlayoffSheetStatus
from fantasy_api.cache import Cached, RefreshableCache
from fantasy_api.config import Settings
from fantasy_api.sources import draftkings
from fantasy_api.sources.draftkings_replay import ReplayTransport
from fantasy_api.sources.google_sheet import SheetError

router = APIRouter(prefix="/best-ball", tags=["best-ball"])


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def draftkings_http(
    settings: Annotated[Settings, Depends(get_settings)],
    live: Annotated[
        bool, Query(description="Fetch from DraftKings instead of the saved responses.")
    ] = False,
) -> AsyncIterator[httpx.AsyncClient]:
    client = _live_draftkings_client(settings) if live else _replay_draftkings_client(settings)

    async with client:
        yield client


def _live_draftkings_client(settings: Settings) -> httpx.AsyncClient:
    if settings.draftkings_cookie is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "DraftKings is not configured: set DRAFTKINGS_COOKIE",
        )
    return draftkings.draftkings_client(settings.draftkings_cookie)


def _replay_draftkings_client(settings: Settings) -> httpx.AsyncClient:
    if settings.draftkings_replay_db is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "No saved DraftKings data: set DRAFTKINGS_REPLAY_DB, or pass live=true",
        )
    return httpx.AsyncClient(transport=ReplayTransport(settings.draftkings_replay_db))


@router.get("/leaderboards")
async def leaderboards(
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[httpx.AsyncClient, Depends(draftkings_http)],
) -> LeaderboardsResponse:
    """Live standings for every DraftKings best-ball league, plus any contests that failed."""

    try:
        page = await draftkings.fetch_live_contests(client)
        contest_ids = draftkings.parse_live_contests(page, settings.draftkings_draft_group_ids)
        fetched = await draftkings.fetch_leaderboards(
            client, contest_ids, max_concurrent=settings.draftkings_max_concurrent_requests
        )
    except draftkings.DraftKingsError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err)) from err

    return LeaderboardsResponse(leaderboards=fetched.leaderboards, failed=fetched.failed)


def playoff_sheet(request: Request) -> RefreshableCache[PlayoffSheet]:
    cache: RefreshableCache[PlayoffSheet] | None = request.app.state.playoff_sheet
    if cache is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Playoff sheet is not configured: "
            "set GOOGLE_SERVICE_ACCOUNT_FILE and GOOGLE_SHEET_PLAYOFF_ID",
        )
    return cache


@router.get("/playoff/combos")
async def playoff_combos(
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
    exclude: Annotated[
        list[str] | None,
        Query(description="Teams expected to miss the playoffs, e.g. exclude=NYJ&exclude=CAR."),
    ] = None,
) -> PlayoffCombosResponse:
    """Super Bowl combo coverage across every playoff roster, from the cached sheet."""

    excluded = sorted({team.strip().upper() for team in exclude or []})
    try:
        combos.check_teams(excluded)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err

    cached = await _read_playoff_sheet(cache.get)
    try:
        coverage = combos.combo_coverage(cached.value.rosters.teams, cached.value.players, excluded)
    except ValueError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"playoff sheet: {err}") from err

    return PlayoffCombosResponse(
        fetched_at=cached.fetched_at,
        excluded=excluded,
        combos=coverage.counts,
        gaps=coverage.gaps,
        rosters=coverage.rosters,
        skipped=cached.value.rosters.skipped,
    )


@router.post("/playoff/refresh")
async def refresh_playoff_sheet(
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
) -> PlayoffSheetStatus:
    """Read the playoff sheet again, e.g. after adding a roster."""

    cached = await _read_playoff_sheet(cache.refresh)
    return PlayoffSheetStatus(
        fetched_at=cached.fetched_at,
        rosters=len(cached.value.rosters.teams),
        players=len(cached.value.players),
        skipped=cached.value.rosters.skipped,
    )


async def _read_playoff_sheet(
    read: Callable[[], Awaitable[Cached[PlayoffSheet]]],
) -> Cached[PlayoffSheet]:
    try:
        return await read()
    except SheetError as err:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"could not read the playoff sheet: {err}"
        ) from err
