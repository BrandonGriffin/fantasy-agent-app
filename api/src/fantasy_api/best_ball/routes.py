import asyncio
import logging
import sqlite3
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Query, Request, status

from fantasy_api.best_ball import combo_health, combos
from fantasy_api.best_ball.adp_history import (
    MAX_AGE,
    AdpList,
    AdpPrice,
    AdpTrend,
    expected_pick,
    is_new,
    last_complete,
    trends,
)
from fantasy_api.best_ball.availability import DEFAULT_SPREAD, AdpSpread, fit_spread
from fantasy_api.best_ball.board_paste import draft_id, parse_board
from fantasy_api.best_ball.clashes import clashes
from fantasy_api.best_ball.draft_store import (
    DraftLoad,
    DraftStore,
    FieldOwnership,
    PodWinSnapshot,
    SuggestionLog,
    UnderdogBoard,
)
from fantasy_api.best_ball.exposure import exposure, overlaps
from fantasy_api.best_ball.future_picks import DraftPlan, fill_picks
from fantasy_api.best_ball.lineup_sim import (
    FuturePick,
    PlayerPoints,
    PlayerSim,
    PlayoffSamples,
    PlayoffSamplesCache,
    RosterRound,
    adp_points,
    expected_games,
    roster_seed,
    simulate_picks,
    simulate_round,
    wild_card_players,
    with_form,
    with_injury,
)
from fantasy_api.best_ball.models import (
    DraftedTeam,
    DraftSpeedRequest,
    DraftsResponse,
    EnteredContest,
    EnteredDraft,
    LeaderboardsResponse,
    LiveDraft,
    LiveDraftResponse,
    LivePick,
    Platform,
    SheetFill,
    UpcomingContest,
)
from fantasy_api.best_ball.odds import (
    MAX_ADJUSTMENT,
    AdjustedForecasts,
    Forecast,
    PlayoffOddsResponse,
    odds_response,
)
from fantasy_api.best_ball.ownership import OwnershipSnapshot
from fantasy_api.best_ball.player_stats import (
    form_for,
    injury_statuses,
    season_form,
    status_for,
)
from fantasy_api.best_ball.playoff import (
    BoardPick,
    BoardRequest,
    BoardResponse,
    DraftHistoryEntry,
    DraftHistoryResponse,
    LaterRound,
    PlayerPriceRow,
    PlayoffCombosResponse,
    PlayoffSheet,
    PlayoffSheetStatus,
    PodPick,
    PodRoster,
    RoundPodRequest,
    RoundPodResponse,
    SitePricesResponse,
    SuggestionsRequest,
    SuggestionsResponse,
    TeamPriceRow,
    round_score,
    score_weights,
)
from fantasy_api.best_ball.playoff_scores import (
    ROUND_NAMES,
    PlayerRound,
    PlayoffRound,
    player_rounds,
)
from fantasy_api.best_ball.pod import (
    POD_SIZE,
    Opponent,
    fill_pod,
    pod_opponents,
    snake_pick,
    snake_slot,
)
from fantasy_api.best_ball.roster_fill import RosterFiller
from fantasy_api.best_ball.round_pods import RoundPod, read_rosters
from fantasy_api.best_ball.second_bye import second_byes
from fantasy_api.best_ball.site_prices import site_prices
from fantasy_api.best_ball.suggestions import (
    PositionLimit,
    Suggestion,
    draft_rounds,
    roster_grid,
    suggest_picks,
    wild_card_lineup,
    with_clashes,
    with_overlap,
    with_second_byes,
    with_simulation,
    with_trends,
)
from fantasy_api.cache import Cached, RefreshableCache
from fantasy_api.config import Settings
from fantasy_api.sources import draftkings
from fantasy_api.sources.draftkings_replay import ReplayTransport
from fantasy_api.sources.espn import EspnError
from fantasy_api.sources.google_sheet import PlayerInfo, SheetError
from fantasy_api.sources.sleeper import SeasonStats, SleeperError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/best-ball", tags=["best-ball"])
SIMULATED = 40
HISTORY_LIMITS = {
    "QB": PositionLimit(min=2, max=2),
    "RB": PositionLimit(min=3, max=4),
    "WR": PositionLimit(min=4, max=5),
    "TE": PositionLimit(min=2, max=2),
}  # the draft helper's DraftKings defaults, for the picks a history entry still has to make
UNDERDOG_HISTORY_LIMITS = {
    "QB": PositionLimit(min=2, max=2),
    "RB": PositionLimit(min=2, max=3),
    "W/T": PositionLimit(min=4, max=6),
}  # and its Underdog ones
STATS_MAX_AGE = timedelta(hours=12)
ODDS_MAX_AGE = timedelta(hours=12)
LIVE_MAX_AGE = timedelta(minutes=1)
DRAFT_START_SHEET_AGE = timedelta(minutes=5)
UNDRAFTED_OWNERSHIP = 0.05  # a DK own % below this shows as 0.0%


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


def draft_store(request: Request) -> DraftStore:
    store: DraftStore = request.app.state.draft_store
    return store


def sheet_filler(request: Request) -> RosterFiller | None:
    filler: RosterFiller | None = request.app.state.roster_filler
    return filler


def playoff_odds(request: Request) -> RefreshableCache[Forecast]:
    cache: RefreshableCache[Forecast] = request.app.state.playoff_odds
    return cache


def adjusted_odds(request: Request) -> AdjustedForecasts:
    forecasts: AdjustedForecasts = request.app.state.adjusted_odds
    return forecasts


def season_stats(request: Request) -> RefreshableCache[SeasonStats]:
    cache: RefreshableCache[SeasonStats] = request.app.state.season_stats
    return cache


def playoff_rounds(request: Request) -> RefreshableCache[dict[int, PlayoffRound]]:
    cache: RefreshableCache[dict[int, PlayoffRound]] = request.app.state.playoff_rounds
    return cache


def playoff_samples(request: Request) -> PlayoffSamplesCache:
    samples: PlayoffSamplesCache = request.app.state.playoff_samples
    return samples


def optional_playoff_sheet(request: Request) -> RefreshableCache[PlayoffSheet] | None:
    cache: RefreshableCache[PlayoffSheet] | None = request.app.state.playoff_sheet
    return cache


@router.get("/drafts")
async def my_drafts(
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[httpx.AsyncClient, Depends(draftkings_http)],
    sheet: Annotated[RefreshableCache[PlayoffSheet] | None, Depends(optional_playoff_sheet)],
    store: Annotated[DraftStore, Depends(draft_store)],
) -> DraftsResponse:
    """Your entered DraftKings contests, with the ones the playoff sheet doesn't have yet first.

    Each draft's state is the one seen when it was last loaded here, so a draft that finished
    is known to be finished only after it has been loaded once.
    """

    try:
        contests = await _entered_contests(client, settings)
    except draftkings.DraftKingsError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err)) from err
    upcoming = await _upcoming_contests(client)

    in_sheet: set[str] = set()
    if sheet is not None:
        cached = await _read_playoff_sheet(sheet.get)
        in_sheet = {team.league_id for team in cached.value.rosters.teams}

    states = store.draft_states()
    drafts = [
        EnteredDraft(
            **contest.model_dump(),
            tournament_name=info.name if (info := upcoming.get(contest.contest_key)) else None,
            entry_fee=info.entry_fee if info else None,
            in_sheet=contest.contest_key in in_sheet,
            state=states.get(contest.contest_key),
        )
        for contest in contests
    ]
    return DraftsResponse(drafts=sorted(drafts, key=lambda draft: draft.in_sheet))


@router.get("/drafts/{contest_key}")
async def live_draft(
    settings: Annotated[Settings, Depends(get_settings)],
    client: Annotated[httpx.AsyncClient, Depends(draftkings_http)],
    store: Annotated[DraftStore, Depends(draft_store)],
    filler: Annotated[RosterFiller | None, Depends(sheet_filler)],
    sheet: Annotated[RefreshableCache[PlayoffSheet] | None, Depends(optional_playoff_sheet)],
    odds: Annotated[RefreshableCache[Forecast], Depends(playoff_odds)],
    adjusted: Annotated[AdjustedForecasts, Depends(adjusted_odds)],
    samples: Annotated[PlayoffSamplesCache, Depends(playoff_samples)],
    stats: Annotated[RefreshableCache[SeasonStats], Depends(season_stats)],
    background: BackgroundTasks,
    contest_key: Annotated[
        str, Path(pattern=r"^\d+$", description="The number in the draft room's URL.")
    ],
    entry: Annotated[
        str | None,
        Query(
            pattern=r"^\d+$",
            description="Your entry key; looked up from DRAFTKINGS_USERNAME when left out.",
        ),
    ] = None,
    name: Annotated[
        str | None, Query(max_length=200, description="The tournament name, for the sheet.")
    ] = None,
    fee: Annotated[
        float | None, Query(ge=0, description="The entry fee in dollars, for the sheet.")
    ] = None,
    live: Annotated[
        bool, Query(description="Fetch from DraftKings; also fills the sheet.")
    ] = False,
) -> LiveDraftResponse:
    """The picks made so far in a DraftKings snake draft, with yours marked.

    Live loads also fill your picks into the playoff sheet's blank Rosters cells. Once your
    last pick is in, your roster's pod win chance is snapshotted in the background.
    """

    try:
        entry_key = entry or await _entry_key(client, settings, contest_key)
        text = await draftkings.fetch_draft_status(client, contest_key, entry_key)
        draft = draftkings.parse_draft_status(text, settings.draftkings_username)
        by_name = draftkings.parse_draft_ownership(text)
    except draftkings.DraftKingsError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err)) from err

    store.record_load(
        DraftLoad(
            contest_key=contest_key,
            fetched_at=datetime.now(UTC),
            draft=draft,
            ownership=by_name,
        )
    )
    fill = await _fill_sheet(filler, sheet, contest_key, draft, name, fee) if live else None
    finished = not draft.my_upcoming_picks and any(pick.mine for pick in draft.picks)
    if finished and sheet is not None and contest_key not in store.pod_win_snapshots():
        background.add_task(
            _snapshot_pod_win, contest_key, sheet, store, odds, adjusted, samples, stats
        )
    return LiveDraftResponse(contest_key=contest_key, entry_key=entry_key, draft=draft, sheet=fill)


@router.put("/drafts/{contest_key}/speed")
async def set_draft_speed(
    body: DraftSpeedRequest,
    filler: Annotated[RosterFiller | None, Depends(sheet_filler)],
    contest_key: Annotated[
        str, Path(pattern=r"^\d+$", description="The number in the draft room's URL.")
    ],
) -> SheetFill:
    """Marks a draft fast or slow in its Rosters block, if its Draft Speed is blank."""
    if filler is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The playoff sheet isn't writable: set GOOGLE_SERVICE_ACCOUNT_FILE and "
            "GOOGLE_SHEET_PLAYOFF_ID",
        )
    return await filler.set_speed(contest_key, body.speed)


async def _fill_sheet(
    filler: RosterFiller | None,
    sheet: RefreshableCache[PlayoffSheet] | None,
    contest_key: str,
    draft: LiveDraft,
    league_name: str | None,
    entry_fee: float | None,
) -> SheetFill | None:
    if filler is None:
        return None
    fill = await filler.fill(contest_key, draft, league_name, entry_fee)
    if fill.written and sheet is not None:
        # Re-read so "Already in sheet" and exposure see the new picks; a failed re-read
        # keeps the old copy, and the next refresh tries again.
        with suppress(SheetError):
            await sheet.refresh()
    return fill


async def _entered_contests(client: httpx.AsyncClient, settings: Settings) -> list[EnteredContest]:
    if settings.draftkings_username is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "DraftKings username is not configured: set DRAFTKINGS_USERNAME",
        )
    text = await draftkings.fetch_entered_contests(client, settings.draftkings_username)
    return draftkings.parse_entered_contests(text)


async def _upcoming_contests(client: httpx.AsyncClient) -> dict[str, UpcomingContest]:
    """Names and fees for the drafts list; without them the list still loads."""
    try:
        page = await draftkings.fetch_live_contests(client)
        return draftkings.parse_upcoming_contests(page)
    except draftkings.DraftKingsError:
        return {}


async def _entry_key(client: httpx.AsyncClient, settings: Settings, contest_key: str) -> str:
    contests = await _entered_contests(client, settings)
    entry_key = next(
        (contest.entry_key for contest in contests if contest.contest_key == contest_key), None
    )
    if entry_key is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"No DraftKings entry in contest {contest_key}"
        )
    return entry_key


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
    store: Annotated[DraftStore, Depends(draft_store)],
    odds: Annotated[RefreshableCache[Forecast], Depends(playoff_odds)],
    adjusted: Annotated[AdjustedForecasts, Depends(adjusted_odds)],
    exclude: Annotated[
        list[str] | None,
        Query(description="Teams expected to miss the playoffs, e.g. exclude=NYJ&exclude=CAR."),
    ] = None,
) -> PlayoffCombosResponse:
    """Super Bowl combo coverage across every playoff roster, from the cached sheet, with
    each combo's health: the chance at least one roster with it advances from its pod."""

    excluded = _excluded_teams(exclude or [])
    cached = await _read_playoff_sheet(cache.get)
    coverage = _coverage(cached.value, excluded)
    chances = _roster_chances(cached.value, store)
    forecast = await _super_bowl_odds(odds, adjusted, {})

    return PlayoffCombosResponse(
        fetched_at=cached.fetched_at,
        excluded=excluded,
        combos=coverage.counts,
        gaps=coverage.gaps,
        rosters=coverage.rosters,
        skipped=cached.value.rosters.skipped,
        health=combo_health.combo_health(
            coverage.rosters,
            chances,
            excluded,
            forecast.value.odds.super_bowls if forecast else None,
        ),
    )


@router.post("/playoff/refresh")
async def refresh_playoff_sheet(
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
    store: Annotated[DraftStore, Depends(draft_store)],
) -> PlayoffSheetStatus:
    """Read the playoff sheet again, e.g. after adding a roster. New ADPs are saved."""

    cached = await _read_playoff_sheet(cache.refresh)
    _record_adp(cached, store)
    return PlayoffSheetStatus(
        fetched_at=cached.fetched_at,
        rosters=len(cached.value.rosters.teams),
        players={platform: len(players) for platform, players in cached.value.players.items()},
        skipped=cached.value.rosters.skipped,
    )


@router.post("/playoff/board")
async def playoff_board(
    body: BoardRequest,
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
    store: Annotated[DraftStore, Depends(draft_store)],
    filler: Annotated[RosterFiller | None, Depends(sheet_filler)],
) -> BoardResponse:
    """The picks on a pasted Underdog draft board, in order and matched to the Underdog ADP
    tab, with your picks to come when your seat is sent.

    With the draft link and your seat too, the board is saved for draft history, replacing
    any earlier paste of the draft, and your matched picks are filled into the Rosters tab
    by the same rules as a DraftKings draft: only blank cells are written.
    """
    found_id = draft_id(body.draft_link) if body.draft_link else None
    if body.draft_link and found_id is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "That isn't an Underdog draft link: copy it from the address bar on the draft page",
        )
    sheet = (await _read_playoff_sheet(cache.get)).value
    board = parse_board(body.text, sheet.players.get(Platform.UNDERDOG, {}).values())
    if not board.picks:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "No picks found: copy the whole draft board from Underdog's draft page",
        )
    teams = board.teams or max(POD_SIZE, max(pick.overall for pick in board.picks))
    if body.seat is not None and body.seat > teams:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Seat {body.seat} is past the {teams} teams"
        )
    next_pick = board.on_the_clock or board.picks[-1].overall + 1
    rounds = draft_rounds(Platform.UNDERDOG)
    if body.advancing >= teams:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Advancing has to be fewer than the {teams} teams on the board",
        )
    saved = False
    fill = None
    if found_id is not None and body.seat is not None:
        store.save_underdog_board(
            UnderdogBoard(
                draft_id=found_id,
                saved_at=datetime.now(UTC),
                teams=teams,
                seat=body.seat,
                advancing=body.advancing,
                picks=[
                    LivePick(
                        overall=pick.overall,
                        round=pick.round,
                        name=pick.player.name if pick.player else pick.shown,
                        nfl_team=pick.nfl_team,
                        drafter="",
                        mine=snake_slot(pick.overall, teams) == body.seat,
                    )
                    for pick in board.picks
                ],
            )
        )
        saved = True
        if filler is not None:
            mine = [
                (pick.round, pick.player.name)
                for pick in board.picks
                if pick.player is not None and snake_slot(pick.overall, teams) == body.seat
            ]
            fill = await filler.fill_underdog(
                found_id, mine, seat=body.seat, rounds=rounds, league_name=body.league_name
            )
            if fill.written:
                with suppress(SheetError):
                    await cache.refresh()
    return BoardResponse(
        teams=teams,
        picks=[
            BoardPick(
                overall=pick.overall,
                round=pick.round,
                seat=snake_slot(pick.overall, teams),
                name=pick.player.name if pick.player else pick.shown,
                position=pick.position,
                nfl_team=pick.nfl_team,
                matched=pick.player is not None,
                mine=snake_slot(pick.overall, teams) == body.seat,
            )
            for pick in board.picks
        ],
        next_pick=next_pick,
        my_upcoming_picks=sorted(
            overall
            for round_number in range(1, rounds + 1)
            if body.seat is not None
            and (overall := snake_pick(round_number, body.seat, teams)) >= next_pick
        ),
        unmatched=[pick.shown for pick in board.picks if pick.player is None],
        draft_id=found_id,
        saved=saved,
        sheet=fill,
    )


@router.get("/playoff/prices")
async def playoff_prices(
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
) -> SitePricesResponse:
    """Each player with an ADP on both sites, and each team, priced on Underdog against
    DraftKings beside your exposure on each. A player's edge is how much later he goes on
    Underdog than his position does, as a share of the draft: positive is cheaper there,
    negative cheaper on DraftKings."""
    cached = await _read_playoff_sheet(cache.get)
    sheet = cached.value
    prices = site_prices(
        sheet.players.get(Platform.DRAFTKINGS, {}),
        sheet.players.get(Platform.UNDERDOG, {}),
        sheet.rosters.teams,
        sheet.player_key,
        dk_picks=POD_SIZE * draft_rounds(Platform.DRAFTKINGS),
        ud_picks=POD_SIZE * draft_rounds(Platform.UNDERDOG),
    )
    return SitePricesResponse(
        fetched_at=cached.fetched_at,
        players=[PlayerPriceRow(**vars(price)) for price in prices.players],
        teams=[TeamPriceRow(**vars(price)) for price in prices.teams],
        position_gaps=prices.position_gaps,
        dk_rosters=prices.dk_rosters,
        ud_rosters=prices.ud_rosters,
    )


@router.post("/playoff/suggestions")
async def playoff_suggestions(
    body: SuggestionsRequest,
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
    store: Annotated[DraftStore, Depends(draft_store)],
    odds: Annotated[RefreshableCache[Forecast], Depends(playoff_odds)],
    adjusted: Annotated[AdjustedForecasts, Depends(adjusted_odds)],
    samples: Annotated[PlayoffSamplesCache, Depends(playoff_samples)],
    stats: Annotated[RefreshableCache[SeasonStats], Depends(season_stats)],
) -> SuggestionsResponse:
    """Rank available players by the combo coverage they'd add to the roster being drafted.

    With odds_weight above 0, combos are weighted by the cached Super Bowl matchup odds,
    re-simulated with any adjustments; if ESPN can't be read, suggestions are unweighted.
    With simulation_weight above 0, the top SIMULATED suggestions are re-ranked by lineup
    simulations run on the same odds; if ESPN can't be read, they're left as they are. Points
    per game blend Sleeper's stats for this season with an ADP guess, or use the guess alone
    if Sleeper can't be read. Players on IR or PUP count as out unless listed as returning.
    Once a draft with DK own % has been loaded, a player with no ADP, an own % that shows as
    0.0% and no picks in your finished drafts isn't suggested, since the field doesn't draft
    him: a backup QB, say.
    The sheet is read again at the start of a draft, and ADPs that changed are saved. How a
    player's ADP has moved scales his score by trend_weight and shifts when he's likely to go.
    Every request is saved to the suggestion log with its response.
    """

    excluded = _excluded_teams(body.exclude)
    byes = _excluded_teams(body.byes)
    adjustments = _checked_adjustments(body.adjustments.items())
    ownership = store.latest_ownership()
    field = store.field_ownership()
    try:
        combos.lineup(body.platform)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err

    cached = await _sheet_for_draft(cache, starting=not _named(body.picks))
    _record_adp(cached, store)
    moved = _adp_trends(body.platform, cached, store)
    sheet = _with_expected_picks(cached.value, body.platform, moved)
    players = sheet.players.get(body.platform, {})
    others = _other_drafts(body, sheet, players, store)
    forecast_odds = (
        await _super_bowl_odds(odds, adjusted, adjustments)
        if body.odds_weight > 0 or body.simulation_weight > 0 or others
        else None
    )
    weighting_odds = forecast_odds if body.odds_weight > 0 else None
    coverage = _coverage(sheet, excluded)
    held_coverage = combo_health.pair_coverage(
        [r for r in coverage.rosters if r.league_id != body.contest_key],
        _roster_chances(sheet, store),
    )
    picks = _named(body.picks)
    taken = _named(body.taken)
    gone = {sheet.player_key(name) for name in [*picks, *taken]}
    roster = [players[key] for key in map(sheet.player_key, picks) if key in players]
    available = _drafted_by_the_field(
        [info for key, info in players.items() if key not in gone], sheet, ownership, field
    )
    spread = _adp_spread(body.platform, sheet, players, store)
    limits: dict[str, PositionLimit] = {
        position: PositionLimit(min=limit.min, max=limit.max)
        for position, limit in body.position_limits.items()
    }
    current_pick = len(picks) + len(taken) + 1

    ranked = suggest_picks(
        body.platform,
        roster,
        available,
        coverage.counts,
        excluded,
        value_weight=body.value_weight,
        later_pick=body.later_pick,
        byes=byes,
        super_bowl_odds=weighting_odds.value.odds.super_bowls if weighting_odds else None,
        odds_weight=body.odds_weight,
        limits=limits,
        weights=score_weights(body),
        current_pick=current_pick,
        spread=spread,
        taken=[players[key] for key in map(sheet.player_key, taken) if key in players],
        held_coverage=held_coverage,
        viability=_viability(body.pod_win, body.advancing, body.pod_size),
    )
    simulation_runs = None
    stats_through_week = None
    pod_win = None
    opponents = _pod(body, sheet, players, store, current_pick)
    playoffs = await samples.get(forecast_odds) if forecast_odds is not None else None
    if playoffs is not None:
        met = clashes(playoffs, [info.nfl_team for info in roster])
        ranked = with_clashes(ranked, met, body.clash_factor)
    shared_byes = second_byes(playoffs, [info.nfl_team for info in roster], byes)
    ranked = with_second_byes(ranked, shared_byes, body.second_bye_factor)
    ranked = with_trends(
        ranked,
        {players[key].name: trend for key, trend in moved.items() if key in players},
        body.trend_weight,
    )
    if body.simulation_weight > 0 and playoffs is not None:
        season = await _season_stats(stats)
        window = [players[sheet.player_key(s.name)] for s in _top(ranked, SIMULATED)]
        returning = {sheet.player_key(name) for name in _named(body.returning)}
        simulations, pod = await asyncio.to_thread(
            _simulate,
            body.platform,
            sheet,
            roster,
            window,
            players.values(),
            season,
            playoffs,
            returning,
            available,
            DraftPlan(
                platform=body.platform,
                picks=_later_picks(body, current_pick),
                current_pick=current_pick,
                spread=spread,
                limits=limits,
            ),
            opponents,
            advancing=body.advancing,
        )
        pod_win = pod.win if pod else None
        ranked = with_simulation(
            ranked,
            simulations,
            body.simulation_weight,
            body.can_wait_factor,
            body.pod_weight,
            body.ceiling_weight,
        )
        simulation_runs = playoffs.runs
        stats_through_week = season.through_week if season else None
    super_bowls = forecast_odds.value.odds.super_bowls if forecast_odds and others else {}
    if super_bowls:
        ranked = with_overlap(ranked, overlaps(others, super_bowls), body.overlap_factor)
    response = SuggestionsResponse(
        fetched_at=cached.fetched_at,
        unknown=[name for name in [*picks, *taken] if sheet.player_key(name) not in players],
        suggestions=_with_ownership(
            _top(ranked, body.limit), sheet, body.platform, ownership, field
        ),
        ownership_fetched_at=ownership.fetched_at if ownership else None,
        field_drafts=field.drafts,
        wild_card=wild_card_lineup(body.platform, roster, byes, excluded),
        roster=roster_grid(body.platform, roster),
        super_bowl_odds_fetched_at=weighting_odds.fetched_at if weighting_odds else None,
        simulation_runs=simulation_runs,
        pod_opponents=len(opponents) if simulation_runs is not None else 0,
        other_drafts=len(others) if super_bowls else 0,
        super_bowl_exposure=exposure(others, super_bowls),
        stats_through_week=stats_through_week,
        availability_picks=spread.picks,
        pod_win=pod_win,
    )
    store.log_suggestions(
        SuggestionLog(
            logged_at=datetime.now(UTC),
            platform=body.platform,
            contest_key=body.contest_key,
            roster_size=len(picks),
            request=body.model_dump_json(),
            response=response.model_dump_json(),
        )
    )
    return response


def _adp_spread(
    platform: Platform,
    sheet: PlayoffSheet,
    players: Mapping[str, PlayerInfo],
    store: DraftStore,
) -> AdpSpread:
    """How far DraftKings picks land from ADP in your finished drafts, which are all
    DraftKings drafts; the defaults for other sites."""
    if platform != Platform.DRAFTKINGS:
        return DEFAULT_SPREAD
    adp_and_pick = []
    for name, overall in store.finished_picks():
        info = players.get(sheet.player_key(name))
        if info is not None and info.adp is not None:
            adp_and_pick.append((info.adp, overall))
    return fit_spread(adp_and_pick)


async def _season_stats(cache: RefreshableCache[SeasonStats]) -> SeasonStats | None:
    """This season's stats, reloaded once they're STATS_MAX_AGE old; None if never read."""
    try:
        cached = await cache.get()
        if datetime.now(UTC) - cached.fetched_at > STATS_MAX_AGE:
            cached = await cache.refresh()
    except SleeperError:
        with suppress(SleeperError):
            return (await cache.get()).value
        return None
    return cached.value


@dataclass(frozen=True)
class PodOutcome:
    """Your pod finished as simulated, and each roster's chance to win it."""

    win: float | None  # yours
    later: list[tuple[FuturePick, PlayerInfo]]  # your picks to come, as simulated
    rosters: list[list[PlayerInfo]]  # the others, picks so far then simulated, in pod order
    shares: tuple[float, ...]  # the others' chances, in pod order


def _player_points(
    platform: Platform,
    sheet: PlayoffSheet,
    pool: Iterable[PlayerInfo],
    season: SeasonStats | None,
    returning: Collection[str],
) -> Callable[[PlayerInfo], PlayerPoints]:
    """Looks up a player's expected points per game, from his ADP in the pool and his season."""
    guesses = adp_points(pool)
    forms = (
        season_form(platform, season.lines, sheet.player_key, season.through_week) if season else {}
    )
    statuses = injury_statuses(season.statuses, sheet.player_key) if season else {}

    def points(info: PlayerInfo) -> PlayerPoints:
        key = sheet.player_key(info.name)
        form = form_for(forms, key, info.nfl_team)
        blended = with_form(guesses.get(info, PlayerPoints(mean=0.0, sd=0.0)), form)
        return with_injury(blended, status_for(statuses, key, info.nfl_team), key in returning)

    return points


def _simulate(
    platform: Platform,
    sheet: PlayoffSheet,
    roster: list[PlayerInfo],
    candidates: list[PlayerInfo],
    pool: Iterable[PlayerInfo],
    season: SeasonStats | None,
    playoffs: PlayoffSamples,
    returning: Collection[str],
    available: list[PlayerInfo],
    plan: DraftPlan,
    opponents: list[Opponent],
    *,
    on_the_clock: bool = True,
    advancing: int = 1,
) -> tuple[dict[str, PlayerSim], PodOutcome | None]:
    points = _player_points(platform, sheet, pool, season, returning)
    pod_rosters = [info for opponent in opponents for info in opponent.roster]
    per_game = {info: points(info) for info in [*roster, *candidates, *available, *pod_rosters]}
    games = expected_games(playoffs)
    value = {info: p.mean * games.get(info.nfl_team, 0.0) for info, p in per_game.items()}
    shared = fill_picks(plan, roster, available, value)
    fills = []
    base_fills = []
    for candidate in candidates:
        others = [info for info in available if info != candidate]
        fills.append(fill_picks(plan, [*roster, candidate], others, value))
        taken_later = any(info == candidate for _, info in shared)
        base_fills.append(fill_picks(plan, roster, others, value) if taken_later else shared)
    pods = None
    if opponents:
        rounds = draft_rounds(platform)
        pods = []
        for candidate, fill in zip(candidates, fills, strict=True):
            yours = {candidate, *(info for _, info in fill)}
            pool = [info for info in available if info not in yours]
            pods.append(fill_pod(platform, opponents, pool, plan.limits, rounds))
    results = simulate_picks(
        platform,
        roster,
        candidates,
        per_game,
        playoffs,
        roster_seed(roster),
        fills,
        base_fills,
        pods,
        advancing,
    )
    if on_the_clock:
        now = replace(plan, picks=[plan.current_pick, *plan.picks])
        shared = fill_picks(now, roster, available, value)
    finished = [*roster, *(info for _, info in shared)]
    outcome = None
    if opponents and finished:
        *rest, last = finished
        pool = [info for info in available if info not in finished]
        pod = fill_pod(platform, opponents, pool, plan.limits, draft_rounds(platform))
        [as_is] = simulate_picks(
            platform,
            rest,
            [last],
            per_game,
            playoffs,
            roster_seed(roster),
            pods=[pod],
            advancing=advancing,
        )
        outcome = PodOutcome(
            win=as_is.pod_win,
            later=shared,
            rosters=pod,
            shares=as_is.pod_shares,
        )
    simulated = {info.name: result for info, result in zip(candidates, results, strict=True)}
    return simulated, outcome


def _pod(
    body: SuggestionsRequest,
    sheet: PlayoffSheet,
    players: Mapping[str, PlayerInfo],
    store: DraftStore,
    current_pick: int,
) -> list[Opponent]:
    """The other rosters in the pod: a loaded DraftKings draft's, or a pasted Underdog
    board's; none for any other draft."""
    if body.platform == Platform.UNDERDOG and body.board:
        picks = [
            LivePick(
                overall=entry.overall,
                round=0,
                name=entry.name,
                nfl_team="",
                drafter="",
                mine=entry.mine,
            )
            for entry in body.board
        ]
        size = body.pod_size
    elif body.platform == Platform.DRAFTKINGS and body.contest_key is not None:
        picks = store.contest_picks(body.contest_key)
        size = POD_SIZE
    else:
        return []
    if not picks:
        return []
    return pod_opponents(
        picks,
        lambda name: players.get(sheet.player_key(name)),
        current_pick,
        draft_rounds(body.platform),
        size,
    )


def _other_drafts(
    body: SuggestionsRequest,
    sheet: PlayoffSheet,
    players: Mapping[str, PlayerInfo],
    store: DraftStore,
) -> list[list[str]]:
    """Your rosters in the other DraftKings drafts loaded here, as their players' NFL
    teams; none for a draft on another site."""
    if body.platform != Platform.DRAFTKINGS:
        return []
    rosters = []
    for contest_key, picks in store.my_picks().items():
        if contest_key == body.contest_key:
            continue
        rosters.append([_nfl_team(pick, sheet, players) for pick in picks])
    return rosters


def _nfl_team(pick: LivePick, sheet: PlayoffSheet, players: Mapping[str, PlayerInfo]) -> str:
    """The sheet's team for the player, so it matches the odds; DraftKings' otherwise."""
    info = players.get(sheet.player_key(pick.name))
    return info.nfl_team if info is not None else pick.nfl_team


def _later_picks(body: SuggestionsRequest, current_pick: int) -> list[int]:
    """Your picks after the current one: those sent, or the later pick alone."""
    picks = body.upcoming_picks or ([body.later_pick] if body.later_pick else [])
    return sorted(pick for pick in set(picks) if pick > current_pick)


def _top(ranked: list[Suggestion], limit: int) -> list[Suggestion]:
    """The first `limit` uncapped suggestions, with any capped ones ranked among them."""
    shown: list[Suggestion] = []
    uncapped = 0
    for suggestion in ranked:
        if uncapped == limit:
            break
        shown.append(suggestion)
        if suggestion.capped is None:
            uncapped += 1
    return shown


async def _super_bowl_odds(
    cache: RefreshableCache[Forecast],
    adjusted: AdjustedForecasts,
    adjustments: Mapping[str, float],
) -> Cached[Forecast] | None:
    """The forecast, reloaded once it's ODDS_MAX_AGE old; None if ESPN was never read."""
    try:
        cached = await cache.get()
    except EspnError:
        return None
    if datetime.now(UTC) - cached.fetched_at > ODDS_MAX_AGE:
        with suppress(EspnError):
            cached = await cache.refresh()
    return await adjusted.get(cached, adjustments)


def _drafted_by_the_field(
    players: list[PlayerInfo],
    sheet: PlayoffSheet,
    snapshot: OwnershipSnapshot | None,
    field: FieldOwnership,
) -> list[PlayerInfo]:
    """The players less those the field doesn't draft: no ADP, a DK own % under
    UNDRAFTED_OWNERSHIP and no picks in your finished drafts. All of them before DK own %
    has been loaded."""
    if snapshot is None:
        return players
    owned = {
        sheet.player_key(name)
        for name, pct in snapshot.by_name.items()
        if pct >= UNDRAFTED_OWNERSHIP
    }
    picked = {sheet.player_key(name) for name, share in field.by_name.items() if share > 0}

    def drafted(info: PlayerInfo) -> bool:
        key = sheet.player_key(info.name)
        return (info.adp is not None and info.adp > 0) or key in owned or key in picked

    return [info for info in players if drafted(info)]


def _with_ownership(
    suggestions: list[Suggestion],
    sheet: PlayoffSheet,
    platform: Platform,
    snapshot: OwnershipSnapshot | None,
    field: FieldOwnership,
) -> list[Suggestion]:
    """Suggestions with DK own % (0 for players DK has no number for), field ownership
    from your finished drafts, and your exposure."""
    rosters = [team for team in sheet.rosters.teams if team.platform == platform]
    held = Counter(
        key for team in rosters for key in {sheet.player_key(p.name) for p in team.picks}
    )
    owned = (
        {sheet.player_key(name): pct for name, pct in snapshot.by_name.items()}
        if snapshot is not None
        else None
    )
    taken: dict[str, float] = {}
    for name, share in field.by_name.items():
        key = sheet.player_key(name)
        taken[key] = max(share, taken.get(key, 0.0))
    return [
        replace(
            suggestion,
            ownership=None if owned is None else owned.get(sheet.player_key(suggestion.name), 0.0),
            exposure=held[sheet.player_key(suggestion.name)] / len(rosters) if rosters else 0.0,
            field_ownership=(
                taken.get(sheet.player_key(suggestion.name), 0.0) if field.drafts else None
            ),
        )
        for suggestion in suggestions
    ]


def _excluded_teams(raw: Iterable[str]) -> list[str]:
    excluded = sorted({team.strip().upper() for team in raw})
    try:
        combos.check_teams(excluded)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    return excluded


def _roster_chances(sheet: PlayoffSheet, store: DraftStore) -> dict[str, float]:
    saved = {key: snapshot.pod_win for key, snapshot in store.pod_win_snapshots().items()}
    boards = {key: (board.teams, board.advancing) for key, board in store.underdog_boards().items()}
    return combo_health.roster_chances(sheet.rosters.teams, saved, boards)


def _viability(pod_win: float | None, advancing: int, pod_size: int) -> float:
    """The roster's pod chance relative to an even share, at most 1; 1 when unknown."""
    if pod_win is None:
        return 1.0
    return min(1.0, pod_win / (advancing / pod_size))


def _coverage(sheet: PlayoffSheet, excluded: Collection[str]) -> combos.ComboCoverage:
    try:
        return combos.combo_coverage(sheet.rosters.teams, sheet.players, excluded, sheet.player_key)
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


async def _sheet_for_draft(
    cache: RefreshableCache[PlayoffSheet], *, starting: bool
) -> Cached[PlayoffSheet]:
    """The cached sheet, read again at the start of a draft so new ADPs count from the first
    pick; the copy already read if that fails."""
    cached = await _read_playoff_sheet(cache.get)
    if starting and datetime.now(UTC) - cached.fetched_at > DRAFT_START_SHEET_AGE:
        with suppress(SheetError):
            return await cache.refresh()
    return cached


def _record_adp(cached: Cached[PlayoffSheet], store: DraftStore) -> None:
    """Saves each site's ADPs if they changed; a failed write never fails the request."""
    try:
        for platform, players in cached.value.players.items():
            last = last_complete(store.adp_lists(platform, cached.fetched_at - MAX_AGE))
            prices = {
                key: AdpPrice(info.name, info.position, info.nfl_team, info.adp)
                for key, info in players.items()
                if info.adp
            }
            if is_new(prices, last):
                store.save_adp_list(AdpList(platform, cached.fetched_at, prices))
    except sqlite3.Error:
        logger.warning("could not save the ADP lists", exc_info=True)


def _adp_trends(
    platform: Platform, cached: Cached[PlayoffSheet], store: DraftStore
) -> dict[str, AdpTrend]:
    try:
        lists = store.adp_lists(platform, cached.fetched_at - 2 * MAX_AGE)
        return trends(lists, POD_SIZE * draft_rounds(platform))
    except sqlite3.Error:
        logger.warning("could not read the ADP history", exc_info=True)
        return {}


def _with_expected_picks(
    sheet: PlayoffSheet, platform: Platform, moved: Mapping[str, AdpTrend]
) -> PlayoffSheet:
    players = {
        key: replace(info, expected_pick=expected_pick(info.adp, moved.get(key)))
        if info.adp
        else info
        for key, info in sheet.players.get(platform, {}).items()
    }
    return replace(sheet, players={**sheet.players, platform: players})


@router.get("/playoff/history")
async def playoff_history(
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
    store: Annotated[DraftStore, Depends(draft_store)],
    odds: Annotated[RefreshableCache[Forecast], Depends(playoff_odds)],
    adjusted: Annotated[AdjustedForecasts, Depends(adjusted_odds)],
    samples: Annotated[PlayoffSamplesCache, Depends(playoff_samples)],
    stats: Annotated[RefreshableCache[SeasonStats], Depends(season_stats)],
    rounds: Annotated[RefreshableCache[dict[int, PlayoffRound]], Depends(playoff_rounds)],
) -> DraftHistoryResponse:
    """Your drafts on the playoff sheet, newest first, each with its chance to advance from
    its pod in Wild Card week: to win it, or for an Underdog pod to finish in its advancing
    spots.

    A draft has a pod chance once its pod's picks are known: a DraftKings draft once it's
    been loaded here, an Underdog draft once its board has been pasted with its draft link.
    The picks not made yet are simulated, yours like the draft helper's later picks within
    its default position limits, the others by ADP. The odds are ESPN's, unadjusted.

    Once the Wild Card round starts, a finished draft's pod is scored instead: points so far
    from Sleeper's stats, with only what's left of each game simulated.
    """
    sheet = (await _read_playoff_sheet(cache.get)).value
    forecast = await _super_bowl_odds(odds, adjusted, {})
    playoffs = await samples.get(forecast) if forecast is not None else None
    season = await _season_stats(stats)
    ratings = forecast.value.ratings if forecast is not None else {}
    live = await _live_rounds(rounds)
    teams = sheet.rosters.teams
    snapshots = store.pod_win_snapshots()
    boards = store.underdog_boards()
    later = store.round_pods()
    entries = await asyncio.to_thread(
        lambda: [
            _history_entry(
                team, sheet, store, season, playoffs, snapshots, boards, live, ratings
            ).model_copy(
                update={
                    "later": [
                        _later_round(pod, team.platform, sheet, season, live, ratings)
                        for pod in later.get(team.league_id, [])
                    ]
                }
            )
            for team in teams
        ]
    )
    now = datetime.now(UTC)
    for entry in entries:
        drafted = entry.picks >= entry.rounds and entry.score is None
        if drafted and entry.pod_win is not None and entry.drafted is None:
            store.save_pod_win_snapshot(
                entry.contest_key, PodWinSnapshot(taken_at=now, pod_win=entry.pod_win)
            )
    return DraftHistoryResponse(
        drafts=sorted(entries, key=lambda entry: entry.draft_date, reverse=True),
        simulation_runs=playoffs.runs if playoffs is not None else None,
        stats_through_week=season.through_week if season and playoffs is not None else None,
    )


@router.post("/playoff/history/{contest_key}/rounds")
async def save_playoff_round_pod(
    contest_key: str,
    body: RoundPodRequest,
    cache: Annotated[RefreshableCache[PlayoffSheet], Depends(playoff_sheet)],
    store: Annotated[DraftStore, Depends(draft_store)],
) -> RoundPodResponse:
    """Save the pod one of your rosters joined after advancing, from its pasted rosters,
    replacing any saved for that round. Your own roster is added if the paste leaves it out."""
    sheet = (await _read_playoff_sheet(cache.get)).value
    team = next((t for t in sheet.rosters.teams if t.league_id == contest_key), None)
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That draft isn't on the playoff sheet")
    size = draft_rounds(team.platform)
    mine = _my_finished_roster(team, store)
    if len(mine) != size:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Load or paste this finished draft in the draft helper first",
        )
    try:
        pasted = read_rosters(
            body.text, sheet.players.get(team.platform, {}), sheet.player_key, size
        )
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    yours = {sheet.player_key(name) for name in mine}
    rosters = [[info.name for info in roster] for roster in pasted.rosters]
    others = [roster for roster in rosters if {sheet.player_key(name) for name in roster} != yours]
    if body.advancing > len(others):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Found {len(others)} other rosters, too few for {body.advancing} to advance",
        )
    store.save_round_pod(
        RoundPod(
            contest_key=contest_key,
            round=body.round,
            saved_at=datetime.now(UTC),
            advancing=body.advancing,
            rosters=[mine, *others],
        )
    )
    return RoundPodResponse(
        rosters=len(others) + 1,
        included_yours=len(others) < len(rosters),
        unmatched=pasted.unmatched,
    )


def _my_finished_roster(team: DraftedTeam, store: DraftStore) -> list[str]:
    if team.platform == Platform.UNDERDOG:
        board = store.underdog_boards().get(team.league_id)
        picks = board.picks if board else []
    else:
        picks = store.contest_picks(team.league_id)
    return [pick.name for pick in picks if pick.mine]


def _history_entry(
    team: DraftedTeam,
    sheet: PlayoffSheet,
    store: DraftStore,
    season: SeasonStats | None,
    playoffs: PlayoffSamples | None,
    snapshots: Mapping[str, PodWinSnapshot],
    boards: Mapping[str, UnderdogBoard],
    live: Mapping[int, PlayoffRound],
    ratings: Mapping[str, float],
) -> DraftHistoryEntry:
    board = boards.get(team.league_id) if team.platform == Platform.UNDERDOG else None
    if team.platform == Platform.UNDERDOG:
        picks = board.picks if board else []
        state = None
    else:
        picks = store.contest_picks(team.league_id)
        state = store.draft_states().get(team.league_id)
    mine = [pick for pick in picks if pick.mine]
    snapshot = snapshots.get(team.league_id)
    entry = DraftHistoryEntry(
        contest_key=team.league_id,
        platform=team.platform,
        league_name=team.league_name,
        entry_fee_cents=team.entry_fee_cents,
        draft_date=team.draft_date,
        state=state,
        picks=len(mine) if picks else len(team.picks),
        rounds=draft_rounds(team.platform),
        advancing=board.advancing if board else 1,
        pod_size=0,
        pod_win=None,
        drafted=snapshot.pod_win if snapshot else None,
        drafted_at=snapshot.taken_at.date() if snapshot else None,
        pod=[],
        wild_card_players=None,
        pod_wild_card_players=None,
    )
    size = board.teams if board else POD_SIZE
    wild_card = live.get(1)
    if (
        playoffs is not None
        and wild_card is not None
        and wild_card.started
        and len(picks) == size * entry.rounds
        and mine
    ):
        return entry.model_copy(
            update=_scored_pod(
                picks, sheet, season, playoffs, wild_card, ratings, team.platform, size, entry
            )
        )
    pod = _pod_now(
        picks,
        sheet,
        store,
        season,
        playoffs,
        platform=team.platform,
        size=size,
        advancing=entry.advancing,
    )
    return entry if pod is None else entry.model_copy(update=pod)


async def _live_rounds(
    cache: RefreshableCache[dict[int, PlayoffRound]],
) -> dict[int, PlayoffRound]:
    """The playoff rounds set so far, reloaded once they're LIVE_MAX_AGE old; none if they
    were never read."""
    try:
        cached = await cache.get()
    except EspnError, SleeperError:
        return {}
    if datetime.now(UTC) - cached.fetched_at > LIVE_MAX_AGE:
        with suppress(EspnError, SleeperError):
            cached = await cache.refresh()
    return cached.value


def _scored_pod(
    picks: list[LivePick],
    sheet: PlayoffSheet,
    season: SeasonStats | None,
    playoffs: PlayoffSamples,
    played: PlayoffRound,
    ratings: Mapping[str, float],
    platform: Platform,
    size: int,
    entry: DraftHistoryEntry,
) -> dict[str, Any]:
    """A finished draft's pod in a round that has started: every roster's points, and its
    chance to finish in the advancing spots."""
    players = sheet.players.get(platform, {})
    by_slot: dict[int, list[LivePick]] = {slot: [] for slot in range(1, size + 1)}
    for pick in picks:
        by_slot[snake_slot(pick.overall, size)].append(pick)
    infos = {pick.overall: players.get(sheet.player_key(pick.name)) for pick in picks}
    rosters = {
        slot: [info for pick in made if (info := infos[pick.overall]) is not None]
        for slot, made in by_slot.items()
    }
    results, rounds = _round_results(
        platform, sheet, season, played, ratings, list(rosters.values()), entry.advancing
    )
    pod = []
    for (slot, made), result in zip(by_slot.items(), results, strict=True):
        pod.append(
            PodRoster(
                slot=slot,
                drafter=made[0].drafter or None,
                mine=made[0].mine,
                pod_win=result.win,
                wild_card_players=wild_card_players(playoffs, rosters[slot]),
                picks=[
                    _scored_pick(
                        pick.overall, pick.name, pick.nfl_team, infos[pick.overall], rounds
                    )
                    for pick in made
                ],
                points=result.points,
                players_left=result.players_left,
            )
        )
    [mine] = [roster for roster in pod if roster.mine]
    others = [roster for roster in pod if not roster.mine]
    return {
        "pod_size": size,
        "pod_win": mine.pod_win,
        "wild_card_players": mine.wild_card_players,
        "pod_wild_card_players": sum(r.wild_card_players or 0 for r in others) / len(others),
        "pod": pod,
        "score": round_score(played, mine, others, entry.advancing),
    }


def _round_results(
    platform: Platform,
    sheet: PlayoffSheet,
    season: SeasonStats | None,
    played: PlayoffRound,
    ratings: Mapping[str, float],
    rosters: list[list[PlayerInfo]],
    advancing: int,
) -> tuple[list[RosterRound], dict[PlayerInfo, PlayerRound]]:
    """Where each roster stands in the round, and each player's part in it."""
    everyone = {info for roster in rosters for info in roster}
    pool = sheet.players.get(platform, {}).values()
    points = _player_points(platform, sheet, pool, season, ())
    earlier = injury_statuses(season.statuses, sheet.player_key) if season else {}
    round_of = player_rounds(platform, played, sheet.player_key, earlier)
    rounds = {info: round_of(info) for info in everyone}
    per_game = {info: points(info) for info in everyone}
    results = simulate_round(platform, rosters, per_game, rounds, played.games, ratings, advancing)
    return results, rounds


def _scored_pick(
    overall: int,
    name: str,
    nfl_team: str,
    info: PlayerInfo | None,
    rounds: Mapping[PlayerInfo, PlayerRound],
) -> PodPick:
    in_round = rounds.get(info) if info else None
    return PodPick(
        overall=overall,
        name=name,
        position=info.position if info else "",
        nfl_team=info.nfl_team if info else nfl_team,
        simulated=False,
        points=round(in_round.points, 2) if in_round and in_round.left < 1 else None,
    )


def _later_round(
    saved: RoundPod,
    platform: Platform,
    sheet: PlayoffSheet,
    season: SeasonStats | None,
    live: Mapping[int, PlayoffRound],
    ratings: Mapping[str, float],
) -> LaterRound:
    """A pasted pod, simulated once every game in its round is set and scored once it starts."""
    players = sheet.players.get(platform, {})
    infos = [[players.get(sheet.player_key(name)) for name in roster] for roster in saved.rosters]
    played = live.get(saved.round)
    results: list[RosterRound] = []
    rounds: dict[PlayerInfo, PlayerRound] = {}
    if played is not None and played.set:
        rosters = [[info for info in roster if info is not None] for roster in infos]
        results, rounds = _round_results(
            platform, sheet, season, played, ratings, rosters, saved.advancing
        )
    started = played is not None and played.started
    pod = []
    for i, names in enumerate(saved.rosters):
        result = results[i] if results else None
        pod.append(
            PodRoster(
                slot=i + 1,
                drafter=None,
                mine=i == 0,
                pod_win=result.win if result else None,
                wild_card_players=None,
                picks=[
                    _scored_pick(number, name, "", info, rounds)
                    for number, (name, info) in enumerate(
                        zip(names, infos[i], strict=True), start=1
                    )
                ],
                points=result.points if result and started else None,
                players_left=result.players_left if result else None,
            )
        )
    mine, *others = pod
    return LaterRound(
        round=saved.round,
        name=ROUND_NAMES[saved.round],
        advancing=saved.advancing,
        pod_size=len(pod),
        pod_win=mine.pod_win,
        score=round_score(played, mine, others, saved.advancing)
        if played is not None and results and started
        else None,
        pod=pod,
    )


def _pod_now(
    picks: list[LivePick],
    sheet: PlayoffSheet,
    store: DraftStore,
    season: SeasonStats | None,
    playoffs: PlayoffSamples | None,
    *,
    platform: Platform = Platform.DRAFTKINGS,
    size: int = POD_SIZE,
    advancing: int = 1,
) -> dict[str, Any] | None:
    """Your roster's pod as it stands: its size, your pod win chance, Wild Card players and
    every roster in it.

    None without your picks or the playoff odds. Picks not made yet are simulated, yours like
    the draft helper's later picks within the default position limits, the others by ADP.
    """
    players = sheet.players.get(platform, {})
    rounds = draft_rounds(platform)
    mine = [pick for pick in picks if pick.mine]
    if not mine or playoffs is None:
        return None

    def find(name: str) -> PlayerInfo | None:
        return players.get(sheet.player_key(name))

    current_pick = len(picks) + 1
    roster = [info for pick in mine if (info := find(pick.name)) is not None]
    opponents = pod_opponents(picks, find, current_pick, rounds, size)
    slot = snake_slot(mine[0].overall, size)
    later = [
        overall
        for round_number in range(1, rounds + 1)
        if (overall := snake_pick(round_number, slot, size)) > current_pick
    ]
    gone = {sheet.player_key(pick.name) for pick in picks}
    available = _drafted_by_the_field(
        [info for key, info in players.items() if key not in gone],
        sheet,
        store.latest_ownership(),
        store.field_ownership(),
    )
    plan = DraftPlan(
        platform=platform,
        picks=later,
        current_pick=current_pick,
        spread=DEFAULT_SPREAD,
        limits=HISTORY_LIMITS if platform == Platform.DRAFTKINGS else UNDERDOG_HISTORY_LIMITS,
    )
    _, outcome = _simulate(
        platform,
        sheet,
        roster,
        [],
        players.values(),
        season,
        playoffs,
        (),
        available,
        plan,
        opponents,
        on_the_clock=False,
        advancing=advancing,
    )
    others = [wild_card_players(playoffs, opponent.roster) for opponent in opponents]
    return {
        "pod_size": len(opponents) + 1,
        "pod_win": outcome.win if outcome else None,
        "wild_card_players": wild_card_players(playoffs, roster),
        "pod_wild_card_players": sum(others) / len(others) if others else None,
        "pod": _pod_rosters(picks, find, opponents, outcome, playoffs, size) if outcome else [],
    }


def _pod_rosters(
    picks: list[LivePick],
    find: Callable[[str], PlayerInfo | None],
    opponents: list[Opponent],
    outcome: PodOutcome,
    playoffs: PlayoffSamples,
    size: int = POD_SIZE,
) -> list[PodRoster]:
    """Every roster in the pod by draft slot: picks made, then the simulated rest."""
    mine = [pick for pick in picks if pick.mine]
    my_slot = snake_slot(mine[0].overall, size)
    drafters = {snake_slot(pick.overall, size): pick.drafter or None for pick in picks}

    def made(pick: LivePick) -> PodPick:
        info = find(pick.name)
        return PodPick(
            overall=pick.overall,
            name=pick.name,
            position=info.position if info else "",
            nfl_team=info.nfl_team if info else pick.nfl_team,
            simulated=False,
        )

    def simulated(overall: int, info: PlayerInfo) -> PodPick:
        return PodPick(
            overall=overall,
            name=info.name,
            position=info.position,
            nfl_team=info.nfl_team,
            simulated=True,
        )

    def finished(made_picks: list[PodPick], rest: list[PodPick]) -> float:
        infos = [info for pick in made_picks if (info := find(pick.name)) is not None]
        rest_infos = [info for pick in rest if (info := find(pick.name)) is not None]
        return wild_card_players(playoffs, [*infos, *rest_infos])

    by_slot = {
        slot: [made(pick) for pick in picks if snake_slot(pick.overall, size) == slot]
        for slot in range(1, size + 1)
    }
    my_rest = [simulated(future.pick, info) for future, info in outcome.later]
    rosters = [
        PodRoster(
            slot=my_slot,
            drafter=drafters.get(my_slot),
            mine=True,
            pod_win=outcome.win,
            wild_card_players=finished(by_slot[my_slot], my_rest),
            picks=[*by_slot[my_slot], *my_rest],
        )
    ]
    slots = [slot for slot in range(1, size + 1) if slot != my_slot]
    for n, (slot, opponent) in enumerate(zip(slots, opponents, strict=True)):
        filled = outcome.rosters[n][len(opponent.roster) :]
        rest = [
            simulated(overall, info) for overall, info in zip(opponent.picks, filled, strict=False)
        ]
        rosters.append(
            PodRoster(
                slot=slot,
                drafter=drafters.get(slot),
                mine=False,
                pod_win=outcome.shares[n] if n < len(outcome.shares) else None,
                wild_card_players=finished(by_slot[slot], rest),
                picks=[*by_slot[slot], *rest],
            )
        )
    return sorted(rosters, key=lambda roster: roster.slot)


async def _snapshot_pod_win(
    contest_key: str,
    cache: RefreshableCache[PlayoffSheet],
    store: DraftStore,
    odds: RefreshableCache[Forecast],
    adjusted: AdjustedForecasts,
    samples: PlayoffSamplesCache,
    stats: RefreshableCache[SeasonStats],
) -> None:
    """Saves your finished roster's pod win chance; skipped if the sheet or odds can't be read."""
    try:
        sheet = (await cache.get()).value
        forecast = await _super_bowl_odds(odds, adjusted, {})
    except SheetError, HTTPException:
        return
    if forecast is None:
        return
    playoffs = await samples.get(forecast)
    season = await _season_stats(stats)
    picks = store.contest_picks(contest_key)
    pod = await asyncio.to_thread(_pod_now, picks, sheet, store, season, playoffs)
    pod_win = pod["pod_win"] if pod else None
    if pod_win is not None:
        store.save_pod_win_snapshot(
            contest_key, PodWinSnapshot(taken_at=datetime.now(UTC), pod_win=float(pod_win))
        )


@router.get("/playoff/odds")
async def get_playoff_odds(
    cache: Annotated[RefreshableCache[Forecast], Depends(playoff_odds)],
    adjusted: Annotated[AdjustedForecasts, Depends(adjusted_odds)],
    adjust: Annotated[
        list[str] | None,
        Query(
            description="Points to add to a team's rating and lines, e.g. adjust=KC:-3 "
            "for an injured quarterback. Re-simulates the first time a set is asked for."
        ),
    ] = None,
) -> PlayoffOddsResponse:
    """Each team's odds of the playoffs, the bye and the Super Bowl, and Super Bowl matchups."""

    adjustments = _adjustments(adjust or [])
    cached = await _read_forecast(cache.get)
    return odds_response(await adjusted.get(cached, adjustments))


@router.post("/playoff/odds/refresh")
async def refresh_playoff_odds(
    cache: Annotated[RefreshableCache[Forecast], Depends(playoff_odds)],
) -> PlayoffOddsResponse:
    """Fetch the schedule, scores and lines from ESPN again and re-simulate."""

    return odds_response(await _read_forecast(cache.refresh))


def _adjustments(raw: Iterable[str]) -> dict[str, float]:
    pairs = []
    for item in raw:
        team, _, points = item.partition(":")
        try:
            pairs.append((team, float(points)))
        except ValueError:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"adjust={item!r}: expected TEAM:points, e.g. KC:-3",
            ) from None
    return _checked_adjustments(pairs)


def _checked_adjustments(pairs: Iterable[tuple[str, float]]) -> dict[str, float]:
    adjustments: dict[str, float] = {}
    for raw_team, value in pairs:
        team = raw_team.strip().upper()
        if not -MAX_ADJUSTMENT <= value <= MAX_ADJUSTMENT:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"{team}: keep adjustments within {MAX_ADJUSTMENT:g} points",
            )
        if team in adjustments:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"adjust: {team} is listed twice"
            )
        adjustments[team] = value
    try:
        combos.check_teams(adjustments)
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    return dict(sorted(adjustments.items()))


async def _read_forecast(
    read: Callable[[], Awaitable[Cached[Forecast]]],
) -> Cached[Forecast]:
    try:
        return await read()
    except EspnError as err:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, f"could not load the schedule from ESPN: {err}"
        ) from err
