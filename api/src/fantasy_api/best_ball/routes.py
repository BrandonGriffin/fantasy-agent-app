from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterable
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from fantasy_api import normalize
from fantasy_api.best_ball import combos
from fantasy_api.best_ball.models import LeaderboardsResponse
from fantasy_api.best_ball.playoff import (
    PlayoffCombosResponse,
    PlayoffSheet,
    PlayoffSheetStatus,
    SuggestionsRequest,
    SuggestionsResponse,
)
from fantasy_api.best_ball.suggestions import suggest_picks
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

    excluded = _excluded_teams(exclude or [])
    cached = await _read_playoff_sheet(cache.get)
    coverage = _coverage(cached.value, excluded)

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
        players={platform: len(players) for platform, players in cached.value.players.items()},
        skipped=cached.value.rosters.skipped,
    )


@router.post("/playoff/suggestions")
async def playoff_suggestions(
    body: SuggestionsRequest,
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
) -> SuggestionsResponse:
    """Rank available players by the combo coverage they'd add to the roster being drafted."""

    excluded = _excluded_teams(body.exclude)
    try:
        combos.lineup(body.platform)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err

    cached = await _read_playoff_sheet(cache.get)
    sheet = cached.value
    coverage = _coverage(sheet, excluded)
    picks = _named(body.picks)
    taken = _named(body.taken)
    gone = {normalize.player_name(name) for name in [*picks, *taken]}
    players = sheet.players.get(body.platform, {})

    ranked = suggest_picks(
        body.platform,
        [players[key] for key in map(normalize.player_name, picks) if key in players],
        [info for key, info in players.items() if key not in gone],
        coverage.counts,
        excluded,
    )
    return SuggestionsResponse(
        fetched_at=cached.fetched_at,
        unknown=[name for name in [*picks, *taken] if normalize.player_name(name) not in players],
        suggestions=ranked[: body.limit],
    )


def _excluded_teams(raw: Iterable[str]) -> list[str]:
    excluded = sorted({team.strip().upper() for team in raw})
    try:
        combos.check_teams(excluded)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    return excluded


def _coverage(sheet: PlayoffSheet, excluded: Collection[str]) -> combos.ComboCoverage:
    try:
        return combos.combo_coverage(sheet.rosters.teams, sheet.players, excluded)
    except ValueError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"playoff sheet: {err}") from err


def _named(names: Iterable[str]) -> list[str]:
    return [name.strip() for name in names if name.strip()]


async def _read_playoff_sheet(
    read: Callable[[], Awaitable[Cached[PlayoffSheet]]],
) -> Cached[PlayoffSheet]:
    try:
        return await read()
    except SheetError as err:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"could not read the playoff sheet: {err}"
        ) from err
