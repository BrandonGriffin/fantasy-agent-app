import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fantasy_api import normalize
from fantasy_api.best_ball.combos import AFC
from fantasy_api.best_ball.draft_store import (
    DraftLoad,
    MemoryDraftStore,
    PodWinSnapshot,
    UnderdogBoard,
)
from fantasy_api.best_ball.lineup_sim import PlayoffSamplesCache
from fantasy_api.best_ball.models import (
    DraftedTeam,
    DraftPick,
    LiveDraft,
    LivePick,
    Platform,
    SheetFill,
)
from fantasy_api.best_ball.odds import Forecast
from fantasy_api.best_ball.playoff import PlayoffSheet
from fantasy_api.best_ball.playoff_scores import PlayoffRound
from fantasy_api.best_ball.pod import snake_pick, snake_slot
from fantasy_api.best_ball.routes import (
    draft_store,
    draftkings_http,
    optional_playoff_sheet,
    playoff_odds,
    playoff_rounds,
    playoff_samples,
    playoff_sheet,
    season_stats,
    sheet_filler,
)
from fantasy_api.best_ball.seeding import Game, LiveGame, SeasonOdds
from fantasy_api.best_ball.suggestions import COVERAGE_TARGET
from fantasy_api.cache import RefreshableCache
from fantasy_api.config import Settings
from fantasy_api.main import create_app
from fantasy_api.sources.espn import EspnError
from fantasy_api.sources.google_sheet import (
    ParsedTeams,
    PlayerInfo,
    SheetLayoutError,
    SkippedBlock,
)
from fantasy_api.sources.sleeper import PlayerStatus, SeasonStats, SleeperError, StatLine

FETCHED_AT = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
SIMULATION_RUNS = 50

PLAYERS = {
    normalize.player_name(name): PlayerInfo(name=name, position=position, nfl_team=team)
    for name, position, team in [
        ("Patrick Mahomes", "QB", "KC"),
        ("Travis Kelce", "TE", "KC"),
        ("Xavier Worthy", "WR", "KC"),
        ("Saquon Barkley", "RB", "PHI"),
        ("A.J. Brown", "WR", "PHI"),
        ("DeVonta Smith", "WR", "PHI"),
        ("Jalen Hurts", "QB", "PHI"),
    ]
}

KC_PHI = [
    "Patrick Mahomes",
    "Travis Kelce",
    "Xavier Worthy",
    "Saquon Barkley",
    "A.J. Brown",
    "DeVonta Smith",
]

FIXTURES = Path(__file__).parent / "fixtures"

SKIPPED = SkippedBlock(block=3, sheet_row=44, reason="Entry Fee: not a dollar amount")


def roster(
    names: list[str], league_id: str, platform: Platform = Platform.DRAFTKINGS
) -> DraftedTeam:
    return DraftedTeam(
        platform=platform,
        league_id=league_id,
        league_type="Playoff",
        league_name="Example Pod",
        entry_fee_cents=300,
        draft_speed="Fast",
        draft_date=date(2026, 12, 1),
        draft_pick=1,
        draft_url="https://example.com/draft/1",
        picks=[
            DraftPick(round=number, overall=number, name=name, slot="", nfl_team="")
            for number, name in enumerate(names, start=1)
        ],
    )


class FakeSheet:
    """Loads a fixed PlayoffSheet, or raises `error`, and counts the loads."""

    def __init__(self, teams: list[DraftedTeam]) -> None:
        self.teams = teams
        self.loads = 0
        self.error: Exception | None = None
        self.draftkings = PLAYERS
        self.underdog: dict[str, PlayerInfo] = {}
        self.aliases: dict[str, str] = {}

    async def __call__(self) -> PlayoffSheet:
        self.loads += 1
        if self.error is not None:
            raise self.error
        return PlayoffSheet(
            rosters=ParsedTeams(teams=self.teams, skipped=[SKIPPED]),
            players={Platform.DRAFTKINGS: self.draftkings, Platform.UNDERDOG: self.underdog},
            aliases=self.aliases,
        )


async def no_stats_yet() -> SeasonStats:
    return SeasonStats(season=2026, through_week=0, lines=[])


def client_with_sheet(
    sheet: FakeSheet,
    store: MemoryDraftStore | None = None,
    odds: Callable[[], Awaitable[Forecast]] | None = None,
    stats: RefreshableCache[SeasonStats] | None = None,
    rounds: dict[int, PlayoffRound] | None = None,
) -> TestClient:
    app = create_app(Settings(_env_file=None))
    cache = RefreshableCache(sheet, clock=lambda: FETCHED_AT)
    app.dependency_overrides[playoff_sheet] = lambda: cache
    samples = PlayoffSamplesCache(runs=SIMULATION_RUNS)
    app.dependency_overrides[playoff_samples] = lambda: samples
    stats_cache = stats or RefreshableCache(no_stats_yet)
    app.dependency_overrides[season_stats] = lambda: stats_cache

    async def load_rounds() -> dict[int, PlayoffRound]:
        return rounds or {}

    rounds_cache = RefreshableCache(load_rounds)
    app.dependency_overrides[playoff_rounds] = lambda: rounds_cache
    if odds is not None:
        odds_cache = RefreshableCache(odds, clock=lambda: FETCHED_AT)
        app.dependency_overrides[playoff_odds] = lambda: odds_cache
    if store is not None:
        app.dependency_overrides[draft_store] = lambda: store
    return TestClient(app)


def test_combos_returns_counts_gaps_and_rosters() -> None:
    sheet = FakeSheet([roster(KC_PHI, "1"), roster([*KC_PHI, "Jalen Hurts"], "2")])
    excluded = sorted(
        {
            "ARI",
            "ATL",
            "BAL",
            "BUF",
            "CAR",
            "CHI",
            "CIN",
            "CLE",
            "DAL",
            "DEN",
            "GB",
            "HOU",
            "IND",
            "JAX",
            "LAC",
            "LAR",
            "LV",
            "MIA",
            "MIN",
            "NE",
            "NO",
            "NYG",
            "NYJ",
            "PIT",
            "SEA",
            "SF",
            "TB",
            "TEN",
            "WAS",
        }
    )

    with client_with_sheet(sheet) as client:
        response = client.get("/best-ball/playoff/combos", params={"exclude": excluded})

    assert response.status_code == 200
    body = response.json()
    health = body.pop("health")
    by_pair = {(h["main"], h["secondary"]): h for h in health}
    assert {pair: h["rosters"] for pair, h in by_pair.items()} == {
        ("DET", "KC"): 0,
        ("KC", "DET"): 0,
        ("PHI", "KC"): 1,
        ("KC", "PHI"): 2,
    }
    assert by_pair["PHI", "KC"]["coverage"] == pytest.approx(1 / 6)
    assert by_pair["KC", "PHI"]["coverage"] == pytest.approx(1 - (5 / 6) ** 2)
    assert [h["thin"] for h in health] == sorted((h["thin"] for h in health), reverse=True)
    assert body == {
        "fetched_at": "2026-12-01T18:00:00Z",
        "excluded": excluded,
        "combos": [
            {"main": "KC", "secondary": "PHI", "rosters": 2, "ideal": 1},
            {"main": "PHI", "secondary": "KC", "rosters": 1, "ideal": 1},
        ],
        "gaps": [{"main": "DET", "secondary": "KC"}, {"main": "KC", "secondary": "DET"}],
        "rosters": [
            {"league_id": "1", "combos": [{"main": "KC", "secondary": "PHI", "ideal": False}]},
            {
                "league_id": "2",
                "combos": [
                    {"main": "KC", "secondary": "PHI", "ideal": True},
                    {"main": "PHI", "secondary": "KC", "ideal": True},
                ],
            },
        ],
        "skipped": [{"block": 3, "sheet_row": 44, "reason": "Entry Fee: not a dollar amount"}],
    }


def test_excluded_teams_are_trimmed_uppercased_and_deduplicated() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.get(
            "/best-ball/playoff/combos", params={"exclude": [" nyj", "CAR", "nyj"]}
        ).json()

    assert body["excluded"] == ["CAR", "NYJ"]
    assert {"main": "KC", "secondary": "CAR"} not in body["gaps"]


def test_unknown_excluded_team_is_rejected_without_reading_the_sheet() -> None:
    sheet = FakeSheet([])

    with client_with_sheet(sheet) as client:
        response = client.get("/best-ball/playoff/combos", params={"exclude": ["KCC"]})

    assert response.status_code == 422
    assert response.json() == {"detail": "unknown teams: KCC"}
    assert sheet.loads == 0


def test_sheet_errors_are_bad_gateway() -> None:
    sheet = FakeSheet([])
    sheet.error = SheetLayoutError("block 2 (sheet row 23): expected 'Draft Progress'")

    with client_with_sheet(sheet) as client:
        response = client.get("/best-ball/playoff/combos")

    assert response.status_code == 502
    assert response.json() == {
        "detail": "could not read the playoff sheet: "
        "block 2 (sheet row 23): expected 'Draft Progress'"
    }


def test_roster_on_a_platform_without_a_playoff_lineup_is_bad_gateway() -> None:
    sheet = FakeSheet([roster(KC_PHI, "1", Platform.DRAFTERS)])

    with client_with_sheet(sheet) as client:
        response = client.get("/best-ball/playoff/combos")

    assert response.status_code == 502
    assert response.json() == {"detail": "playoff sheet: no playoff lineup for Drafters"}


def test_combos_reads_the_sheet_once() -> None:
    sheet = FakeSheet([roster(KC_PHI, "1")])

    with client_with_sheet(sheet) as client:
        client.get("/best-ball/playoff/combos")
        client.get("/best-ball/playoff/combos")

    assert sheet.loads == 1


def test_refresh_reloads_the_sheet() -> None:
    sheet = FakeSheet([roster(KC_PHI, "1")])

    with client_with_sheet(sheet) as client:
        client.get("/best-ball/playoff/combos")
        sheet.teams = [roster(KC_PHI, "1"), roster(KC_PHI, "2")]
        refreshed = client.post("/best-ball/playoff/refresh")
        combos = client.get("/best-ball/playoff/combos").json()

    assert refreshed.status_code == 200
    assert refreshed.json() == {
        "fetched_at": "2026-12-01T18:00:00Z",
        "rosters": 2,
        "players": {"DraftKings": len(PLAYERS), "Underdog": 0},
        "skipped": [{"block": 3, "sheet_row": 44, "reason": "Entry Fee: not a dollar amount"}],
    }
    assert sheet.loads == 2
    assert combos["combos"][0]["rosters"] == 2


def test_refresh_errors_are_bad_gateway() -> None:
    sheet = FakeSheet([])
    sheet.error = SheetLayoutError("Rosters tab is empty")

    with client_with_sheet(sheet) as client:
        response = client.post("/best-ball/playoff/refresh")

    assert response.status_code == 502


def test_unconfigured_playoff_sheet_is_service_unavailable(client: TestClient) -> None:
    for response in (
        client.get("/best-ball/playoff/combos"),
        client.post("/best-ball/playoff/refresh"),
    ):
        assert response.status_code == 503
        assert response.json() == {
            "detail": "Playoff sheet is not configured: "
            "set GOOGLE_SERVICE_ACCOUNT_FILE and GOOGLE_SHEET_PLAYOFF_ID"
        }


def test_configured_settings_give_the_app_a_playoff_cache(tmp_path: Path) -> None:
    key_file = tmp_path / "key.json"
    key_file.write_text("{}", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        google_service_account_file=key_file,
        google_sheet_playoff_id="sheet-id",
    )

    app = create_app(settings)

    assert isinstance(app.state.playoff_sheet, RefreshableCache)


ONE_AWAY = ["Patrick Mahomes", "Travis Kelce", "Xavier Worthy", "Saquon Barkley", "A.J. Brown"]


def test_suggestions_rank_available_players_by_combo_value() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["fetched_at"] == "2026-12-01T18:00:00Z"
    assert body["unknown"] == []
    assert [s["name"] for s in body["suggestions"]] == ["DeVonta Smith", "Jalen Hurts"]
    assert body["suggestions"][0] == {
        "name": "DeVonta Smith",
        "position": "WR",
        "nfl_team": "PHI",
        "adp": None,
        "value": 0.0,
        "can_wait": False,
        "availability": None,
        "ownership": None,
        "exposure": 0.0,
        "field_ownership": None,
        "on_bye": False,
        "wild_card_gain": 1,
        "capped": None,
        "simulation": None,
        "combo": 1.5,
        "open_pair_bonus": 0.0,
        "teammates": 2,
        "stack_factor": 1.0,
        "teams": 2,
        "team_factor": 1.0,
        "super_bowl_overlap": None,
        "clashes": [],
        "second_bye": None,
        "adp_trend": None,
        "parts": {
            "value": 0.0,
            "combo": 1.0,
            "open_pair": 0.0,
            "wild_card": 0.0,
            "points": 0.0,
            "pod": 0.0,
            "upside": 0.0,
            "bye_factor": 1.0,
            "wait_factor": 1.0,
            "clash_factor": 1.0,
            "second_bye_factor": 1.0,
            "trend_factor": 1.0,
            "overlap_factor": 1.0,
        },
        "score": 1.0,
        "impacts": [
            {
                "main": "KC",
                "secondary": "PHI",
                "rosters": 0,
                "need_before": 1,
                "need_after": 0,
                "ideal": False,
                "value": 1.5,
                "super_bowl_odds": None,
                "open": False,
                "coverage": 0.0,
            }
        ],
    }


def test_suggestions_value_pairs_by_how_open_your_rosters_leave_them() -> None:
    with client_with_sheet(FakeSheet([roster(KC_PHI, "1")])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        ).json()

    [smith] = [s for s in body["suggestions"] if s["name"] == "DeVonta Smith"]
    open_share = 1 - (1 / 6) / COVERAGE_TARGET
    assert smith["combo"] == pytest.approx(1.5 * open_share)
    assert smith["impacts"][0]["coverage"] == pytest.approx(1 / 6)
    assert smith["impacts"][0]["rosters"] == 1


def test_suggestions_leave_out_taken_players_and_report_unknown_names() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": [*ONE_AWAY, "  ", "Not A Player"],
                "taken": ["devonta smith", "Someone Else"],
            },
        ).json()

    assert [s["name"] for s in body["suggestions"]] == ["Jalen Hurts"]
    assert body["unknown"] == ["Not A Player", "Someone Else"]


def test_suggestions_respect_the_limit() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "limit": 1},
        ).json()

    assert [s["name"] for s in body["suggestions"]] == ["DeVonta Smith"]


def test_suggestions_are_logged_with_the_draft_they_were_for() -> None:
    store = MemoryDraftStore()
    request = {"platform": "DraftKings", "picks": ONE_AWAY, "limit": 1, "contest_key": "100000101"}

    with client_with_sheet(FakeSheet([]), store) as client:
        body = client.post("/best-ball/playoff/suggestions", json=request).json()

    [log] = store.suggestion_logs()
    assert log.platform == "DraftKings"
    assert log.contest_key == "100000101"
    assert log.roster_size == len(ONE_AWAY)
    assert json.loads(log.request)["picks"] == ONE_AWAY
    assert json.loads(log.request)["value_weight"] == 1.0
    assert json.loads(log.response) == body


def test_suggestions_without_a_draft_are_logged_without_one() -> None:
    store = MemoryDraftStore()

    with client_with_sheet(FakeSheet([]), store) as client:
        client.post("/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": []})

    [log] = store.suggestion_logs()
    assert log.contest_key is None
    assert log.roster_size == 0


def test_suggestions_reject_a_contest_key_that_isnt_a_number() -> None:
    store = MemoryDraftStore()

    with client_with_sheet(FakeSheet([]), store) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": [], "contest_key": "../1"},
        )

    assert response.status_code == 422
    assert store.suggestion_logs() == []


def test_suggestions_use_the_bonuses_and_factors_sent() -> None:
    def smith_combo(**weights: float) -> float:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "value_weight": 0, **weights},
        ).json()
        combo: float = body["suggestions"][0]["combo"]
        return combo

    with client_with_sheet(FakeSheet([])) as client:
        default, doubled = smith_combo(), smith_combo(complete_bonus=2.0)

    assert default == pytest.approx(1.5)
    assert doubled == pytest.approx(2.5)


@pytest.mark.parametrize(
    "weights",
    [
        {"can_wait_factor": 1.5},
        {"bye_over_cap_factor": -0.1},
        {"complete_bonus": 6},
        {"teammate_factor": 1.5},
    ],
)
def test_suggestions_reject_weights_out_of_range(weights: dict[str, float]) -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": [], **weights},
        )

    assert response.status_code == 422


def test_capped_suggestions_stay_in_rank_but_dont_count_toward_the_limit() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ONE_AWAY,
                "limit": 1,
                "position_limits": {"WR": {"min": 0, "max": 2}},
            },
        ).json()

    assert [(s["name"], s["capped"]) for s in body["suggestions"]] == [
        ("DeVonta Smith", "Already 2 WR (max 2)"),
        ("Jalen Hurts", None),
    ]


def test_suggestions_reject_a_min_over_its_max() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": [],
                "position_limits": {"QB": {"min": 3, "max": 2}},
            },
        )

    assert response.status_code == 422


def test_suggestions_take_underdog_limits_on_w_t() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "Underdog",
                "picks": [],
                "position_limits": {"W/T": {"min": 4, "max": 6}},
            },
        )

    assert response.status_code == 200


def test_suggestions_reject_a_platform_without_a_playoff_lineup() -> None:
    sheet = FakeSheet([])

    with client_with_sheet(sheet) as client:
        response = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "Drafters", "picks": []}
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "no playoff lineup for Drafters"}
    assert sheet.loads == 0


def test_suggestions_reject_unknown_excluded_teams() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "Underdog", "picks": [], "exclude": ["kc", "XYZ"]},
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "unknown teams: XYZ"}


def test_suggestions_report_the_wild_card_lineup_and_bye_teams() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "byes": ["kc"]},
        ).json()

    assert body["wild_card"] == {"filled": 2, "slots": 6, "bye_players": 3, "bye_cap": 3}
    by_name = {s["name"]: s for s in body["suggestions"]}
    assert by_name["DeVonta Smith"]["on_bye"] is False


def test_suggestions_without_byes_still_report_the_wild_card_lineup() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        ).json()

    assert body["wild_card"] == {"filled": 5, "slots": 6, "bye_players": 0, "bye_cap": 3}


def test_suggestions_lay_out_the_roster_being_drafted() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ["Patrick Mahomes", "Saquon Barkley"]},
        ).json()

    assert body["roster"]["teams"] == ["KC", "PHI"]
    assert body["roster"]["rows"][0] == {
        "slot": "QB",
        "players": [{"name": "Patrick Mahomes", "position": "QB", "nfl_team": "KC"}],
    }
    assert body["roster"]["needs"] == ["WR", "WR", "TE", "FLX"]


async def kc_phi_favored() -> Forecast:
    odds = SeasonOdds(runs=100, teams={}, super_bowls={("KC", "PHI"): 0.5, ("BUF", "DET"): 0.5})
    return Forecast(season=2026, games=[], ratings={}, odds=odds)


async def espn_down() -> Forecast:
    raise EspnError("ESPN returned HTTP 503 for week 7")


def test_suggestions_weight_combos_by_super_bowl_odds() -> None:
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": KC_PHI[:5], "odds_weight": 0.5},
        ).json()

    assert body["super_bowl_odds_fetched_at"] == "2026-12-01T18:00:00Z"
    [smith] = [s for s in body["suggestions"] if s["name"] == "DeVonta Smith"]
    assert smith["impacts"][0]["super_bowl_odds"] == 0.5


def test_suggestions_are_unweighted_when_espn_is_down() -> None:
    with client_with_sheet(FakeSheet([]), odds=espn_down) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": KC_PHI[:5], "odds_weight": 0.5},
        )

    assert response.status_code == 200
    assert response.json()["super_bowl_odds_fetched_at"] is None


def test_suggestions_weight_combos_by_odds_re_simulated_with_your_adjustments() -> None:
    def smith_score(adjustments: dict[str, float]) -> float:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": KC_PHI[:5],
                "odds_weight": 0.5,
                "adjustments": adjustments,
            },
        ).json()
        return float(next(s["score"] for s in body["suggestions"] if s["name"] == "DeVonta Smith"))

    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        favored = smith_score({})
        adjusted = smith_score({"kc": -3})

    # The fake base odds give KC-PHI half of all Super Bowls; any re-simulation gives less.
    assert adjusted < favored


@pytest.mark.parametrize("adjustments", [{"XYZ": 1}, {"KC": 20}, {"KC": 1, "kc": 2}])
def test_suggestions_reject_bad_adjustments(adjustments: dict[str, float]) -> None:
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": [], "adjustments": adjustments},
        )

    assert response.status_code == 422


def test_suggestions_without_an_odds_weight_never_read_the_odds() -> None:
    with client_with_sheet(FakeSheet([]), odds=espn_down) as client:
        body = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": KC_PHI[:5]}
        ).json()

    assert body["super_bowl_odds_fetched_at"] is None
    assert all(i["super_bowl_odds"] is None for s in body["suggestions"] for i in s["impacts"])


def test_suggestions_reject_unknown_bye_teams() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": [], "byes": ["XYZ"]},
        )

    assert response.status_code == 422
    assert response.json() == {"detail": "unknown teams: XYZ"}


def test_suggestions_sheet_errors_are_bad_gateway() -> None:
    sheet = FakeSheet([])
    sheet.error = SheetLayoutError("Rosters tab is empty")

    with client_with_sheet(sheet) as client:
        response = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": []}
        )

    assert response.status_code == 502


def test_suggestions_use_the_drafting_sites_players_and_adp() -> None:
    sheet = FakeSheet([])
    sheet.underdog = {
        key: replace(info, adp=float(rank)) for rank, (key, info) in enumerate(PLAYERS.items())
    }
    del sheet.underdog["jalenhurts"]

    with client_with_sheet(sheet) as client:
        underdog = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "Underdog", "picks": ONE_AWAY}
        ).json()
        draftkings = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        ).json()

    assert [(s["name"], s["adp"]) for s in underdog["suggestions"]] == [("DeVonta Smith", 5.0)]
    assert [(s["name"], s["adp"]) for s in draftkings["suggestions"]] == [
        ("DeVonta Smith", None),
        ("Jalen Hurts", None),
    ]


def test_combos_read_each_roster_with_its_sites_players() -> None:
    sheet = FakeSheet([roster(KC_PHI, "dk"), roster(KC_PHI, "ud", Platform.UNDERDOG)])

    with client_with_sheet(sheet) as client:
        body = client.get("/best-ball/playoff/combos").json()

    assert [(r["league_id"], len(r["combos"])) for r in body["rosters"]] == [("dk", 1), ("ud", 0)]


def test_nicknames_count_as_the_player_they_stand_for() -> None:
    sheet = FakeSheet([roster([*KC_PHI[:-1], "Smitty"], "1")])
    sheet.aliases = {"smitty": "devontasmith"}

    with client_with_sheet(sheet) as client:
        combos = client.get("/best-ball/playoff/combos").json()
        suggestions = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "taken": ["Smitty"]},
        ).json()

    assert len(combos["rosters"][0]["combos"]) == 1
    assert [s["name"] for s in suggestions["suggestions"]] == ["Jalen Hurts"]
    assert suggestions["unknown"] == []


def test_suggestions_mark_players_who_can_wait_until_the_later_pick() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "later_pick": 30},
        ).json()

    assert all(s["can_wait"] for s in body["suggestions"])
    assert body["suggestions"][0]["score"] == 0.5


def test_suggestions_reject_a_negative_value_weight() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": [], "value_weight": -1},
        )

    assert response.status_code == 422


def with_adp(name: str, adp: float) -> dict[str, PlayerInfo]:
    key = normalize.player_name(name)
    return PLAYERS | {key: replace(PLAYERS[key], adp=adp)}


def test_suggestions_show_dk_ownership_and_my_exposure() -> None:
    sheet = FakeSheet([roster(KC_PHI, "1"), roster(ONE_AWAY, "2")])
    sheet.draftkings = with_adp("Jalen Hurts", 40.0)
    store = MemoryDraftStore()
    draft = LiveDraft(state="InProgress", next_pick_deadline=None, picks=[], my_upcoming_picks=[])
    store.record_load(
        DraftLoad(
            contest_key="100000101",
            fetched_at=FETCHED_AT,
            draft=draft,
            ownership={"DeVonta Smith": 3.2},
        )
    )

    with client_with_sheet(sheet, store) as client:
        body = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        ).json()

    assert body["ownership_fetched_at"] == "2026-12-01T18:00:00Z"
    by_name = {s["name"]: s for s in body["suggestions"]}
    assert by_name["DeVonta Smith"]["ownership"] == 3.2
    assert by_name["DeVonta Smith"]["exposure"] == 0.5
    assert by_name["Jalen Hurts"]["ownership"] == 0.0
    assert by_name["Jalen Hurts"]["exposure"] == 0.0


def test_suggestions_show_how_often_players_went_in_your_finished_drafts() -> None:
    store = MemoryDraftStore()
    for contest_key, names in [("100000101", ["DeVonta Smith"]), ("100000102", [])]:
        picks = [
            LivePick(overall=1, round=1, name=name, nfl_team="PHI", drafter="user01", mine=False)
            for name in names
        ]
        draft = LiveDraft(
            state="Completed", next_pick_deadline=None, picks=picks, my_upcoming_picks=[]
        )
        store.record_load(
            DraftLoad(contest_key=contest_key, fetched_at=FETCHED_AT, draft=draft, ownership={})
        )

    with client_with_sheet(FakeSheet([]), store) as client:
        body = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        ).json()

    assert body["field_drafts"] == 2
    by_name = {s["name"]: s for s in body["suggestions"]}
    assert by_name["DeVonta Smith"]["field_ownership"] == 0.5
    assert by_name["Jalen Hurts"]["field_ownership"] == 0.0


@pytest.mark.parametrize(
    ("hurts_owned", "hurts_adp", "suggested"),
    [(0.04, None, False), (0.05, None, True), (0.0, 40.0, True)],
)
def test_a_player_the_field_doesnt_draft_is_not_suggested(
    hurts_owned: float, hurts_adp: float | None, suggested: bool
) -> None:
    sheet = FakeSheet([])
    if hurts_adp is not None:
        sheet.draftkings = with_adp("Jalen Hurts", hurts_adp)
    store = MemoryDraftStore()
    draft = LiveDraft(state="InProgress", next_pick_deadline=None, picks=[], my_upcoming_picks=[])
    store.record_load(
        DraftLoad(
            contest_key="100000101",
            fetched_at=FETCHED_AT,
            draft=draft,
            ownership={"DeVonta Smith": 3.2, "Jalen Hurts": hurts_owned},
        )
    )

    with client_with_sheet(sheet, store) as client:
        body = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        ).json()

    names = [s["name"] for s in body["suggestions"]]
    assert ("Jalen Hurts" in names) is suggested
    assert "DeVonta Smith" in names


def test_suggestions_have_no_dk_ownership_before_a_draft_is_loaded() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        ).json()

    assert body["ownership_fetched_at"] is None
    assert body["field_drafts"] == 0
    assert body["suggestions"][0]["field_ownership"] is None
    assert body["suggestions"][0]["ownership"] is None
    assert body["suggestions"][0]["exposure"] == 0.0


def test_simulated_suggestions_show_lineup_odds_for_each_player() -> None:
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "simulation_weight": 1},
        )

    body = response.json()
    assert body["simulation_runs"] == SIMULATION_RUNS
    assert body["super_bowl_odds_fetched_at"] is None
    for suggestion in body["suggestions"]:
        simulation = suggestion["simulation"]
        assert 0 <= simulation["counted"] <= 1
        assert 0 <= simulation["games"] <= 4
        assert simulation["points"] >= 0
    named = [s["simulation"]["best_matchup"] for s in body["suggestions"]]
    assert any(named)
    assert all(0 < matchup["share"] <= 1 for matchup in named if matchup)


def test_simulation_fills_your_later_picks() -> None:
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ONE_AWAY,
                "simulation_weight": 1,
                "upcoming_picks": [30, 20, 3],
            },
        ).json()

    for suggestion in body["suggestions"]:
        later = suggestion["simulation"]["future"]
        assert [pick["pick"] for pick in later] == [20, 30][: len(later)]
        assert suggestion["name"] not in {pick["name"] for pick in later}
        assert not {pick["name"] for pick in later} & set(ONE_AWAY)
    assert any(suggestion["simulation"]["future"] for suggestion in body["suggestions"])


def test_a_loaded_draft_simulates_each_players_chance_to_win_the_pod() -> None:
    store = MemoryDraftStore()
    picks = [
        LivePick(
            overall=1, round=1, name="Patrick Mahomes", nfl_team="KC", drafter="me", mine=True
        ),
        LivePick(overall=2, round=1, name="Jalen Hurts", nfl_team="PHI", drafter="u2", mine=False),
    ]
    draft = LiveDraft(
        state="InProgress", next_pick_deadline=None, picks=picks, my_upcoming_picks=[]
    )
    store.record_load(
        DraftLoad(contest_key="100000101", fetched_at=FETCHED_AT, draft=draft, ownership={})
    )
    request = {
        "platform": "DraftKings",
        "picks": ["Patrick Mahomes"],
        "taken": ["Jalen Hurts"],
        "simulation_weight": 1,
    }

    with client_with_sheet(FakeSheet([]), store, odds=kc_phi_favored) as client:
        loaded = client.post(
            "/best-ball/playoff/suggestions", json={**request, "contest_key": "100000101"}
        ).json()
        typed = client.post("/best-ball/playoff/suggestions", json=request).json()

    assert loaded["pod_opponents"] == 5
    assert all(0 <= s["simulation"]["pod_win"] <= 1 for s in loaded["suggestions"])
    assert typed["pod_opponents"] == 0
    assert all(s["simulation"]["pod_win"] is None for s in typed["suggestions"])
    assert 0 <= loaded["pod_win"] <= 1
    assert typed["pod_win"] is None


def history_store(picks: list[LivePick], state: str) -> MemoryDraftStore:
    store = MemoryDraftStore()
    draft = LiveDraft(state=state, next_pick_deadline=None, picks=picks, my_upcoming_picks=[])
    store.record_load(
        DraftLoad(contest_key="100000101", fetched_at=FETCHED_AT, draft=draft, ownership={})
    )
    return store


def test_draft_history_lists_your_drafts_newest_first_with_pod_win_chances() -> None:
    older = roster(["Patrick Mahomes"], "100000101")
    newer = roster(["Jalen Hurts"], "100000102").model_copy(
        update={"draft_date": date(2026, 12, 3)}
    )
    store = history_store(
        [
            LivePick(
                overall=1, round=1, name="Patrick Mahomes", nfl_team="KC", drafter="me", mine=True
            ),
            LivePick(
                overall=2, round=1, name="Jalen Hurts", nfl_team="PHI", drafter="u2", mine=False
            ),
        ],
        "InProgress",
    )

    with client_with_sheet(FakeSheet([older, newer]), store, odds=kc_phi_favored) as client:
        body = client.get("/best-ball/playoff/history").json()

    assert body["simulation_runs"] == SIMULATION_RUNS
    loaded, unloaded = body["drafts"][1], body["drafts"][0]
    assert [unloaded["contest_key"], loaded["contest_key"]] == ["100000102", "100000101"]
    assert loaded["state"] == "InProgress"
    assert loaded["picks"] == 1
    assert loaded["rounds"] == 12
    assert loaded["pod_size"] == 6
    assert 0 <= loaded["pod_win"] <= 1
    assert loaded["drafted"] is None
    assert loaded["wild_card_players"] >= 0
    assert unloaded["state"] is None
    assert unloaded["picks"] == 1
    assert unloaded["pod_size"] == 0
    assert unloaded["pod_win"] is None


def test_draft_history_has_no_pod_win_chances_when_espn_is_down() -> None:
    store = history_store(
        [
            LivePick(
                overall=1, round=1, name="Patrick Mahomes", nfl_team="KC", drafter="me", mine=True
            )
        ],
        "InProgress",
    )

    with client_with_sheet(
        FakeSheet([roster(["Patrick Mahomes"], "100000101")]), store, odds=espn_down
    ) as client:
        body = client.get("/best-ball/playoff/history").json()

    assert body["simulation_runs"] is None
    assert body["drafts"][0]["pod_win"] is None


def test_your_other_loaded_drafts_discount_players_from_super_bowls_they_cover() -> None:
    store = MemoryDraftStore()
    for contest_key, names in [
        ("100000101", ["Patrick Mahomes", "Travis Kelce", "Xavier Worthy"]),
        ("100000102", ["Saquon Barkley"]),
    ]:
        picks = [
            LivePick(overall=i, round=1, name=name, nfl_team="KC", drafter="me", mine=True)
            for i, name in enumerate(names, start=1)
        ]
        draft = LiveDraft(
            state="Completed", next_pick_deadline=None, picks=picks, my_upcoming_picks=[]
        )
        store.record_load(
            DraftLoad(contest_key=contest_key, fetched_at=FETCHED_AT, draft=draft, ownership={})
        )
    request = {"platform": "DraftKings", "picks": ["Saquon Barkley"], "contest_key": "100000102"}

    with client_with_sheet(FakeSheet([]), store, odds=kc_phi_favored) as client:
        body = client.post("/best-ball/playoff/suggestions", json=request).json()

    assert body["other_drafts"] == 1
    assert body["super_bowl_exposure"] == [
        {"afc": "BUF", "nfc": "DET", "odds": 0.5, "rosters": 0},
        {"afc": "KC", "nfc": "PHI", "odds": 0.5, "rosters": 1},
    ]
    overlap = {s["nfl_team"]: s["super_bowl_overlap"] for s in body["suggestions"]}
    assert overlap["PHI"] == 1.0


def test_simulation_is_skipped_when_espn_is_down() -> None:
    with client_with_sheet(FakeSheet([]), odds=espn_down) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "simulation_weight": 1},
        )

    body = response.json()
    assert response.status_code == 200
    assert body["simulation_runs"] is None
    assert all(s["simulation"] is None for s in body["suggestions"])


def test_suggestions_are_not_simulated_unless_asked() -> None:
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        response = client.post(
            "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": ONE_AWAY}
        )

    body = response.json()
    assert body["simulation_runs"] is None
    assert all(s["simulation"] is None for s in body["suggestions"])


def test_a_simulation_weight_of_0_skips_the_simulation() -> None:
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "simulation_weight": 0},
        )

    assert response.json()["simulation_runs"] is None


def test_the_simulation_bonus_scales_with_its_weight() -> None:
    def scores(weight: float) -> dict[str, float]:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ONE_AWAY,
                "simulation_weight": weight,
                "ceiling_weight": 0,
            },
        )
        return {s["name"]: s["score"] for s in response.json()["suggestions"]}

    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        unweighted = scores(0)
        light, heavy = scores(1), scores(3)

    for name, base in unweighted.items():
        assert heavy[name] - base == pytest.approx(3 * (light[name] - base))
    assert max(heavy[name] - unweighted[name] for name in unweighted) == pytest.approx(3)


def test_the_ceiling_bonus_scales_with_its_weight() -> None:
    def scores(weight: float) -> dict[str, float]:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ONE_AWAY,
                "simulation_weight": 1,
                "ceiling_weight": weight,
            },
        )
        return {s["name"]: s["score"] for s in response.json()["suggestions"]}

    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored) as client:
        unweighted = scores(0)
        light, heavy = scores(1), scores(3)

    for name, base in unweighted.items():
        assert heavy[name] - base == pytest.approx(3 * (light[name] - base))
    assert any(heavy[name] > unweighted[name] for name in unweighted)


def test_suggestions_reject_a_simulation_weight_over_10() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": [], "simulation_weight": 11},
        )

    assert response.status_code == 422


SMITH_WEEKS = [
    StatLine(
        name="DeVonta Smith",
        position="WR",
        team="PHI",
        week=week,
        stats={"rec": 6.0, "rec_yd": 80.0, "rec_tgt": 8.0},
        injury_status="Questionable",
    )
    for week in (1, 2, 3)
]
SMITH_QUESTIONABLE = PlayerStatus("DeVonta Smith", "WR", "PHI", "Questionable")


def simulate_one_away(client: TestClient) -> dict[str, Any]:
    response = client.post(
        "/best-ball/playoff/suggestions",
        json={"platform": "DraftKings", "picks": ONE_AWAY, "simulation_weight": 1},
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def by_name(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {suggestion["name"]: suggestion for suggestion in body["suggestions"]}


def test_simulation_blends_sleeper_stats_into_points_per_game() -> None:
    async def three_weeks() -> SeasonStats:
        return SeasonStats(
            season=2026, through_week=3, lines=SMITH_WEEKS, statuses=[SMITH_QUESTIONABLE]
        )

    stats = RefreshableCache(three_weeks)
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored, stats=stats) as client:
        body = simulate_one_away(client)

    assert body["stats_through_week"] == 3
    smith = by_name(body)["DeVonta Smith"]["simulation"]
    hurts = by_name(body)["Jalen Hurts"]["simulation"]
    assert smith["season_games"] == 3
    assert smith["injury_status"] == "Questionable"
    assert smith["recent"]["games"] == 3
    assert smith["recent"]["share"] == 1.0
    assert smith["recent"]["share_of"] == "targets"
    assert hurts["season_games"] == 0
    assert hurts["recent"] is None


def test_players_on_ir_are_counted_out_unless_listed_as_returning() -> None:
    async def smith_on_ir() -> SeasonStats:
        status = PlayerStatus("DeVonta Smith", "WR", "PHI", "IR")
        return SeasonStats(season=2026, through_week=3, lines=SMITH_WEEKS, statuses=[status])

    stats = RefreshableCache(smith_on_ir)
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored, stats=stats) as client:
        out = by_name(simulate_one_away(client))["DeVonta Smith"]["simulation"]
        back = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ONE_AWAY,
                "simulation_weight": 1,
                "returning": [" devonta smith ", ""],
            },
        ).json()

    returning = by_name(back)["DeVonta Smith"]["simulation"]
    assert (out["ruled_out"], out["per_game"], out["points"]) == (True, 0.0, 0.0)
    assert (returning["ruled_out"], returning["injury_status"]) == (False, "IR")
    assert returning["per_game"] > 0


def test_simulation_uses_adp_alone_when_sleeper_is_down() -> None:
    async def sleeper_down() -> SeasonStats:
        raise SleeperError("could not reach Sleeper: ConnectError")

    stats = RefreshableCache(sleeper_down)
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored, stats=stats) as client:
        body = simulate_one_away(client)

    assert body["simulation_runs"] == SIMULATION_RUNS
    assert body["stats_through_week"] is None
    assert all(s["simulation"]["season_games"] == 0 for s in body["suggestions"])


def test_stale_stats_are_reloaded_and_kept_if_the_reload_fails() -> None:
    loads: list[int] = []

    async def first_then_down() -> SeasonStats:
        loads.append(len(loads))
        if len(loads) > 1:
            raise SleeperError("Sleeper returned HTTP 503")
        return SeasonStats(season=2026, through_week=3, lines=SMITH_WEEKS)

    stats = RefreshableCache(first_then_down, clock=lambda: datetime(2026, 1, 1, tzinfo=UTC))
    with client_with_sheet(FakeSheet([]), odds=kc_phi_favored, stats=stats) as client:
        body = simulate_one_away(client)

    assert len(loads) == 2
    assert body["stats_through_week"] == 3


def finished_draft_picks() -> list[LivePick]:
    names = [*KC_PHI, "Jalen Hurts"]
    return [
        LivePick(
            overall=snake_pick(number, 1),
            round=number,
            name=names[(number - 1) % len(names)],
            nfl_team="",
            drafter="me",
            mine=True,
        )
        for number in range(1, 13)
    ]


def test_draft_history_snapshots_a_finished_drafts_pod_win_the_first_time() -> None:
    store = history_store(finished_draft_picks(), "Completed")
    sheet = FakeSheet([roster(["Patrick Mahomes"], "100000101")])

    with client_with_sheet(sheet, store, odds=kc_phi_favored) as client:
        first = client.get("/best-ball/playoff/history").json()["drafts"][0]
        again = client.get("/best-ball/playoff/history").json()["drafts"][0]

    assert first["picks"] == 12
    assert first["drafted"] is None
    assert again["drafted"] == first["pod_win"]
    assert again["drafted_at"] is not None
    assert store.pod_win_snapshots()["100000101"].pod_win == first["pod_win"]


def test_draft_history_shows_the_snapshot_beside_the_pod_win_now() -> None:
    store = history_store(finished_draft_picks(), "Completed")
    taken = PodWinSnapshot(taken_at=FETCHED_AT, pod_win=0.5)
    store.save_pod_win_snapshot("100000101", taken)

    with client_with_sheet(
        FakeSheet([roster(["Patrick Mahomes"], "100000101")]), store, odds=kc_phi_favored
    ) as client:
        entry = client.get("/best-ball/playoff/history").json()["drafts"][0]

    assert entry["drafted"] == 0.5
    assert entry["drafted_at"] == FETCHED_AT.date().isoformat()
    assert store.pod_win_snapshots()["100000101"] == taken


def full_pod() -> list[LivePick]:
    """A finished six-team draft: Hurts and Barkley are mine, Mahomes and Kelce slot 2's."""
    named = {1: "Jalen Hurts", 12: "Saquon Barkley", 2: "Patrick Mahomes", 11: "Travis Kelce"}
    return [
        LivePick(
            overall=overall,
            round=(overall - 1) // 6 + 1,
            name=named.get(overall, f"Fixture Player {overall}"),
            nfl_team="",
            drafter="me" if snake_slot(overall, 6) == 1 else f"user0{snake_slot(overall, 6)}",
            mine=snake_slot(overall, 6) == 1,
        )
        for overall in range(1, 73)
    ]


def wild_card_round(left: float) -> dict[int, PlayoffRound]:
    def line(name: str, position: str, team: str, yards: int) -> StatLine:
        stats = {"gp": 1.0, "rush_yd": float(yards)}
        return StatLine(name=name, position=position, team=team, week=1, stats=stats)

    game = LiveGame(Game(week=1, home="KC", away="PHI"), left)
    lines = (
        [
            line("Jalen Hurts", "QB", "PHI", 50),
            line("Saquon Barkley", "RB", "PHI", 90),
            line("Patrick Mahomes", "QB", "KC", 20),
            line("Travis Kelce", "TE", "KC", 60),
        ]
        if left < 1
        else []
    )
    return {1: PlayoffRound(1, [game], lines)}


def test_draft_history_scores_a_finished_draft_once_the_wild_card_round_starts() -> None:
    store = history_store(full_pod(), "Completed")
    store.save_pod_win_snapshot("100000101", PodWinSnapshot(taken_at=FETCHED_AT, pod_win=0.4))
    sheet = FakeSheet([roster(["Jalen Hurts"], "100000101")])

    with client_with_sheet(
        sheet, store, odds=kc_phi_favored, rounds=wild_card_round(0.0)
    ) as client:
        entry = client.get("/best-ball/playoff/history").json()["drafts"][0]

    assert entry["score"] == {
        "round": 1,
        "name": "Wild Card",
        "finished": False,
        "points": 14.0,
        "place": 1,
        "margin": 6.0,
        "players_left": 0,
    }
    assert entry["pod_win"] == 1
    assert entry["drafted"] == 0.4
    mine, second = entry["pod"][0], entry["pod"][1]
    assert (mine["points"], second["points"]) == (14.0, 8.0)
    assert [pick["points"] for pick in mine["picks"][:3]] == [5.0, 9.0, None]


def test_draft_history_does_not_snapshot_a_pod_under_way_as_the_chance_at_your_last_pick() -> None:
    store = history_store(full_pod(), "Completed")
    sheet = FakeSheet([roster(["Jalen Hurts"], "100000101")])

    with client_with_sheet(
        sheet, store, odds=kc_phi_favored, rounds=wild_card_round(0.4)
    ) as client:
        entry = client.get("/best-ball/playoff/history").json()["drafts"][0]

    assert entry["score"]["players_left"] == 2
    assert 0 < entry["pod_win"] < 1
    assert store.pod_win_snapshots() == {}


def test_draft_history_simulates_the_pod_until_the_wild_card_round_starts() -> None:
    store = history_store(full_pod(), "Completed")
    sheet = FakeSheet([roster(["Jalen Hurts"], "100000101")])

    with client_with_sheet(
        sheet, store, odds=kc_phi_favored, rounds=wild_card_round(1.0)
    ) as client:
        entry = client.get("/best-ball/playoff/history").json()["drafts"][0]

    assert entry["score"] is None
    assert "100000101" in store.pod_win_snapshots()


def finished_draft_room(request: httpx.Request) -> httpx.Response:
    status = json.loads((FIXTURES / "draftkings_draft_status.json").read_text("utf-8"))
    status["draftLifecycleState"] = "Completed"
    status["draftBoard"] = [pick for pick in status["draftBoard"] if pick.get("playerId")]
    names = {500000001: "Patrick Mahomes", 500000002: "Saquon Barkley", 500000003: "Jalen Hurts"}
    for player in status["playerPool"]["draftablePlayers"]:
        player["displayName"] = names.get(player["playerId"], player["displayName"])
    return httpx.Response(200, json=status)


def test_loading_a_draft_after_your_last_pick_snapshots_its_pod_win() -> None:
    store = MemoryDraftStore()
    app = create_app(Settings(_env_file=None, draftkings_username="fixture-me"))
    sheet_cache = RefreshableCache(FakeSheet([]), clock=lambda: FETCHED_AT)
    odds_cache = RefreshableCache(kc_phi_favored, clock=lambda: FETCHED_AT)
    samples = PlayoffSamplesCache(runs=SIMULATION_RUNS)
    stats_cache = RefreshableCache(no_stats_yet)

    async def mock_draftkings_http() -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(finished_draft_room)) as client:
            yield client

    app.dependency_overrides.update(
        {
            draftkings_http: mock_draftkings_http,
            optional_playoff_sheet: lambda: sheet_cache,
            playoff_odds: lambda: odds_cache,
            playoff_samples: lambda: samples,
            season_stats: lambda: stats_cache,
            draft_store: lambda: store,
        }
    )

    with TestClient(app) as client:
        response = client.get("/best-ball/drafts/100000101", params={"entry": "200000101"})

    assert response.status_code == 200
    assert response.json()["draft"]["my_upcoming_picks"] == []
    snapshot = store.pod_win_snapshots()["100000101"]
    assert 0 <= snapshot.pod_win <= 1


def test_draft_history_shows_every_roster_in_the_pod() -> None:
    store = history_store(
        [
            LivePick(
                overall=1, round=1, name="Patrick Mahomes", nfl_team="KC", drafter="me", mine=True
            ),
            LivePick(
                overall=2, round=1, name="Jalen Hurts", nfl_team="PHI", drafter="user02", mine=False
            ),
        ],
        "InProgress",
    )

    with client_with_sheet(
        FakeSheet([roster(["Patrick Mahomes"], "100000101")]), store, odds=kc_phi_favored
    ) as client:
        entry = client.get("/best-ball/playoff/history").json()["drafts"][0]

    pod = entry["pod"]
    assert [roster["slot"] for roster in pod] == [1, 2, 3, 4, 5, 6]
    mine, second = pod[0], pod[1]
    assert mine["mine"] is True
    assert mine["drafter"] == "me"
    assert mine["pod_win"] == entry["pod_win"]
    assert mine["picks"][0] == {
        "overall": 1,
        "name": "Patrick Mahomes",
        "position": "QB",
        "nfl_team": "KC",
        "simulated": False,
        "points": None,
    }
    assert all(pick["simulated"] for pick in mine["picks"][1:])
    assert second["drafter"] == "user02"
    assert second["picks"][0]["name"] == "Jalen Hurts"
    assert pod[2]["drafter"] is None
    assert sum(roster["pod_win"] for roster in pod) == pytest.approx(1.0)


UNDERDOG = {
    normalize.player_name(name): PlayerInfo(name=name, position=position, nfl_team=team, adp=adp)
    for name, position, team, adp in [
        ("Christian McCaffrey", "RB", "SF", 1.0),
        ("Jahmyr Gibbs", "RB", "DET", 2.0),
        ("Patrick Mahomes", "QB", "KC", 3.0),
        ("Travis Kelce", "W/T", "KC", 4.0),
        ("Xavier Worthy", "W/T", "KC", 5.0),
        ("Saquon Barkley", "RB", "PHI", 6.0),
        ("A.J. Brown", "W/T", "PHI", 7.0),
        ("DeVonta Smith", "W/T", "PHI", 8.0),
        ("Jalen Hurts", "QB", "PHI", 9.0),
    ]
}


def underdog_block(shown: str, overall: int, position: str, team: str, pick: str) -> str:
    return f"{shown}\n\n{overall}\n\n{position} - {team}\n\n{shown}\n{pick}"


def underdog_sheet() -> FakeSheet:
    sheet = FakeSheet([])
    sheet.underdog = UNDERDOG
    return sheet


def test_a_pasted_board_comes_back_in_order_with_your_picks() -> None:
    text = (FIXTURES / "underdog_board.txt").read_text()

    with client_with_sheet(underdog_sheet()) as client:
        body = client.post("/best-ball/playoff/board", json={"text": text, "seat": 2}).json()

    assert body["teams"] == 6
    assert body["next_pick"] == 49
    assert [pick["overall"] for pick in body["picks"]] == list(range(1, 49))
    assert body["picks"][0] == {
        "overall": 1,
        "round": 1,
        "seat": 1,
        "name": "Christian McCaffrey",
        "position": "RB",
        "nfl_team": "SF",
        "matched": True,
        "mine": False,
    }
    mine = [pick["overall"] for pick in body["picks"] if pick["mine"]]
    assert mine == [snake_pick(number, 2) for number in range(1, 9)]
    assert body["picks"][1]["name"] == "Jahmyr Gibbs"
    assert body["my_upcoming_picks"] == [50, 59]
    assert "G. Kittle" in body["unmatched"]
    assert "C. McCaffrey" not in body["unmatched"]


def test_a_board_without_a_seat_has_no_picks_of_yours() -> None:
    text = underdog_block("C. McCaffrey", 1, "RB", "SF", "1.1")

    with client_with_sheet(underdog_sheet()) as client:
        body = client.post("/best-ball/playoff/board", json={"text": text}).json()

    assert body["teams"] == 6
    assert body["next_pick"] == 2
    assert not body["picks"][0]["mine"]
    assert body["my_upcoming_picks"] == []


def test_a_paste_with_no_board_is_rejected() -> None:
    with client_with_sheet(underdog_sheet()) as client:
        response = client.post("/best-ball/playoff/board", json={"text": "QB\nRB\nW/T"})

    assert response.status_code == 422
    assert "No picks found" in response.json()["detail"]


def test_a_seat_past_the_teams_on_the_board_is_rejected() -> None:
    text = (FIXTURES / "underdog_board.txt").read_text()

    with client_with_sheet(underdog_sheet()) as client:
        response = client.post("/best-ball/playoff/board", json={"text": text, "seat": 7})

    assert response.status_code == 422


def test_an_underdog_board_simulates_the_pod_with_its_advancing_spots() -> None:
    board = [
        {"overall": 1, "name": "Patrick Mahomes", "mine": True},
        {"overall": 2, "name": "Jalen Hurts", "mine": False},
        {"overall": 3, "name": "Christian McCaffrey", "mine": False},
    ]
    request = {
        "platform": "Underdog",
        "picks": ["Patrick Mahomes"],
        "taken": ["Jalen Hurts", "Christian McCaffrey"],
        "simulation_weight": 1,
        "board": board,
        "pod_size": 6,
    }

    with client_with_sheet(underdog_sheet(), odds=kc_phi_favored) as client:
        one = client.post("/best-ball/playoff/suggestions", json=request).json()
        two = client.post("/best-ball/playoff/suggestions", json={**request, "advancing": 2}).json()
        typed = client.post("/best-ball/playoff/suggestions", json={**request, "board": []}).json()

    assert one["pod_opponents"] == 5
    assert typed["pod_opponents"] == 0
    assert typed["pod_win"] is None
    assert 0 <= one["pod_win"] <= two["pod_win"] <= 1


def test_advancing_has_to_be_fewer_than_the_pod() -> None:
    with client_with_sheet(underdog_sheet()) as client:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "Underdog", "picks": [], "pod_size": 6, "advancing": 6},
        )

    assert response.status_code == 422


DRAFT_ID = "0a1b2c3d-0000-4000-8000-00000000abcd"
DRAFT_LINK = f"https://app.underdogsports.com/draft/{DRAFT_ID.upper()}"


class FakeFiller:
    """Records what an Underdog board would fill into the sheet."""

    def __init__(self) -> None:
        self.fills: list[dict[str, Any]] = []

    async def fill_underdog(
        self,
        draft_id: str,
        picks: list[tuple[int, str]],
        *,
        seat: int,
        rounds: int,
        league_name: str | None = None,
    ) -> SheetFill:
        self.fills.append(
            {
                "draft_id": draft_id,
                "picks": picks,
                "seat": seat,
                "rounds": rounds,
                "league_name": league_name,
            }
        )
        return SheetFill(sheet_row=22, written=len(picks), error=None)


def test_a_board_with_its_draft_link_is_saved_and_your_picks_go_to_the_sheet() -> None:
    text = "\n\n".join(
        [
            underdog_block("P. Mahomes", 1, "QB", "KC", "1.1"),
            underdog_block("J. Hurts", 2, "QB", "PHI", "1.2"),
            underdog_block("G. Kittle", 11, "W/T", "SF", "2.5"),
            underdog_block("T. Kelce", 12, "W/T", "KC", "2.6"),
        ]
    )
    store = MemoryDraftStore()
    filler = FakeFiller()
    request = {"text": text, "seat": 1, "draft_link": DRAFT_LINK, "advancing": 2}

    with client_with_sheet(underdog_sheet(), store) as client:
        client.app.dependency_overrides[sheet_filler] = lambda: filler  # type: ignore[attr-defined]
        body = client.post("/best-ball/playoff/board", json=request).json()

    assert body["draft_id"] == DRAFT_ID
    assert body["saved"] is True
    assert body["sheet"] == {"sheet_row": 22, "written": 2, "error": None, "draft_speed": None}
    assert filler.fills == [
        {
            "draft_id": DRAFT_ID,
            "picks": [(1, "Patrick Mahomes"), (2, "Travis Kelce")],
            "seat": 1,
            "rounds": 10,
            "league_name": None,
        }
    ]
    saved = store.underdog_boards()[DRAFT_ID]
    assert (saved.teams, saved.seat, saved.advancing) == (6, 1, 2)
    assert [pick.name for pick in saved.picks if pick.mine] == ["Patrick Mahomes", "Travis Kelce"]
    assert [pick.name for pick in saved.picks] == [
        "Patrick Mahomes",
        "Jalen Hurts",
        "G. Kittle",
        "Travis Kelce",
    ]


def test_a_board_without_its_draft_link_or_seat_is_not_saved() -> None:
    text = underdog_block("P. Mahomes", 1, "QB", "KC", "1.1")
    store = MemoryDraftStore()
    filler = FakeFiller()

    with client_with_sheet(underdog_sheet(), store) as client:
        client.app.dependency_overrides[sheet_filler] = lambda: filler  # type: ignore[attr-defined]
        no_link = client.post("/best-ball/playoff/board", json={"text": text, "seat": 1}).json()
        no_seat = client.post(
            "/best-ball/playoff/board", json={"text": text, "draft_link": DRAFT_LINK}
        ).json()

    assert no_link["saved"] is False
    assert no_link["sheet"] is None
    assert no_seat["draft_id"] == DRAFT_ID
    assert no_seat["saved"] is False
    assert store.underdog_boards() == {}
    assert filler.fills == []


def test_a_link_without_a_draft_id_is_rejected() -> None:
    text = underdog_block("P. Mahomes", 1, "QB", "KC", "1.1")

    with client_with_sheet(underdog_sheet()) as client:
        response = client.post(
            "/best-ball/playoff/board",
            json={"text": text, "seat": 1, "draft_link": "https://app.underdogsports.com/lobby"},
        )

    assert response.status_code == 422
    assert "draft link" in response.json()["detail"]


def test_draft_history_lists_an_underdog_draft_with_its_pasted_pod() -> None:
    team = roster(["Patrick Mahomes"], DRAFT_ID, Platform.UNDERDOG)
    sheet = underdog_sheet()
    sheet.teams = [team]
    store = MemoryDraftStore()
    store.save_underdog_board(
        UnderdogBoard(
            draft_id=DRAFT_ID,
            saved_at=FETCHED_AT,
            teams=6,
            seat=1,
            advancing=2,
            picks=[
                LivePick(
                    overall=1, round=1, name="Patrick Mahomes", nfl_team="KC", drafter="", mine=True
                ),
                LivePick(
                    overall=2, round=1, name="Jalen Hurts", nfl_team="PHI", drafter="", mine=False
                ),
            ],
        )
    )

    with client_with_sheet(sheet, store, odds=kc_phi_favored) as client:
        [entry] = client.get("/best-ball/playoff/history").json()["drafts"]

    assert entry["platform"] == "Underdog"
    assert entry["rounds"] == 10
    assert entry["advancing"] == 2
    assert entry["pod_size"] == 6
    assert 0 <= entry["pod_win"] <= 1
    assert [roster["slot"] for roster in entry["pod"]] == [1, 2, 3, 4, 5, 6]
    assert all(roster["drafter"] is None for roster in entry["pod"])
    assert sum(roster["pod_win"] for roster in entry["pod"]) == pytest.approx(2.0)


def test_draft_history_lists_an_underdog_draft_without_a_board_unsimulated() -> None:
    sheet = underdog_sheet()
    sheet.teams = [roster(["Patrick Mahomes"], DRAFT_ID, Platform.UNDERDOG)]

    with client_with_sheet(sheet, MemoryDraftStore(), odds=kc_phi_favored) as client:
        [entry] = client.get("/best-ball/playoff/history").json()["drafts"]

    assert entry["platform"] == "Underdog"
    assert entry["picks"] == 1
    assert entry["advancing"] == 1
    assert entry["pod_size"] == 0
    assert entry["pod_win"] is None


def test_prices_compare_each_player_on_both_sites_with_your_exposure() -> None:
    sheet = underdog_sheet()
    sheet.draftkings = {
        normalize.player_name(name): PlayerInfo(
            name=name, position=position, nfl_team=team, adp=adp
        )
        for name, position, team, adp in [
            ("Patrick Mahomes", "QB", "KC", 3.6),
            ("Jalen Hurts", "QB", "PHI", 10.8),
            ("Travis Kelce", "TE", "KC", 7.2),
        ]
    }
    sheet.teams = [roster(["Patrick Mahomes", "Travis Kelce"], "100000101")]

    with client_with_sheet(sheet) as client:
        body = client.get("/best-ball/playoff/prices").json()

    assert body["dk_rosters"] == 1
    assert body["ud_rosters"] == 0
    edges = [player["edge"] for player in body["players"]]
    assert len(edges) == 3
    assert edges == sorted(edges, reverse=True)
    kelce = next(player for player in body["players"] if player["name"] == "Travis Kelce")
    assert kelce["position"] == "TE"
    assert kelce["dk_exposure"] == 1
    assert kelce["ud_exposure"] == 0
    assert kelce["capped"] is False
    assert {team["nfl_team"] for team in body["teams"]} == {"KC", "PHI"}


def test_a_roster_below_an_even_share_of_its_pod_gets_less_combo_credit() -> None:
    with client_with_sheet(FakeSheet([])) as client:
        body = client.post(
            "/best-ball/playoff/suggestions",
            json={"platform": "DraftKings", "picks": ONE_AWAY, "pod_win": 1 / 12},
        ).json()

    [smith] = [s for s in body["suggestions"] if s["name"] == "DeVonta Smith"]
    assert smith["score"] == pytest.approx(0.5)


def test_suggestions_discount_teams_that_could_meet_yours_in_the_wild_card_round() -> None:
    def suggestions(factor: float) -> dict[str, dict[str, Any]]:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ["Patrick Mahomes"],
                "odds_weight": 1,
                "value_weight": 1,
                "clash_factor": factor,
                "limit": 30,
            },
        )
        return {s["name"]: s for s in response.json()["suggestions"]}

    sheet = FakeSheet([])
    rivals = [PlayerInfo(f"{team} Back", "RB", team, value=50.0) for team in sorted(AFC - {"KC"})]
    sheet.draftkings = PLAYERS | {normalize.player_name(info.name): info for info in rivals}

    with client_with_sheet(sheet, odds=kc_phi_favored) as client:
        off, on = suggestions(1), suggestions(0)

    clashing = [name for name, s in on.items() if any(c["wild_card"] > 0 for c in s["clashes"])]
    assert clashing
    for name in clashing:
        odds = sum(clash["wild_card"] for clash in on[name]["clashes"])
        assert {clash["team"] for clash in on[name]["clashes"]} == {"KC"}
        assert on[name]["score"] == pytest.approx(off[name]["score"] * (1 - odds))


def test_suggestions_discount_a_second_bye_team() -> None:
    def suggestions(byes: list[str]) -> dict[str, dict[str, Any]]:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ["Patrick Mahomes"],
                "byes": byes,
                "wild_card_bonus": 0,
            },
        )
        return {s["name"]: s for s in response.json()["suggestions"]}

    with client_with_sheet(FakeSheet([])) as client:
        one, both = suggestions(["KC"]), suggestions(["KC", "PHI"])

    assert one["Jalen Hurts"]["second_bye"] is None
    assert both["Jalen Hurts"]["second_bye"] == {"team": "KC", "odds": 1.0}
    assert both["Jalen Hurts"]["score"] == pytest.approx(one["Jalen Hurts"]["score"] * 0.25)
    assert both["Travis Kelce"]["score"] == pytest.approx(one["Travis Kelce"]["score"])


def priced(adps: dict[str, float]) -> dict[str, PlayerInfo]:
    return {
        key: replace(info, adp=adps.get(info.name, 50.0), value=10.0)
        for key, info in PLAYERS.items()
    }


def test_new_adps_are_saved_and_scale_scores_and_the_odds_of_lasting() -> None:
    def suggestions(weight: float) -> dict[str, dict[str, Any]]:
        response = client.post(
            "/best-ball/playoff/suggestions",
            json={
                "platform": "DraftKings",
                "picks": ["Patrick Mahomes"],
                "later_pick": 20,
                "trend_weight": weight,
            },
        )
        return {s["name"]: s for s in response.json()["suggestions"]}

    store = MemoryDraftStore()
    sheet = FakeSheet([])
    sheet.draftkings = priced({"Travis Kelce": 40.0, "Saquon Barkley": 10.0})
    reads = iter([FETCHED_AT, FETCHED_AT + timedelta(days=2), FETCHED_AT + timedelta(days=3)])
    cache = RefreshableCache(sheet, clock=lambda: next(reads))

    with client_with_sheet(sheet, store) as client:
        app = cast(FastAPI, client.app)
        app.dependency_overrides[playoff_sheet] = lambda: cache
        before = suggestions(0.5)
        sheet.draftkings = priced({"Travis Kelce": 20.0, "Saquon Barkley": 20.0})
        client.post("/best-ball/playoff/refresh")
        client.post("/best-ball/playoff/refresh")
        off, on = suggestions(0), suggestions(0.5)

    assert before["Travis Kelce"]["adp_trend"] is None
    assert len(store.adp_lists(Platform.DRAFTKINGS)) == 2
    assert store.adp_lists(Platform.UNDERDOG) == []
    assert on["Travis Kelce"]["adp_trend"]["rise"] == 20.0
    assert on["Saquon Barkley"]["adp_trend"]["rise"] == -10.0
    assert on["Travis Kelce"]["score"] == pytest.approx(off["Travis Kelce"]["score"] * 1.25)
    assert on["Saquon Barkley"]["score"] == pytest.approx(off["Saquon Barkley"]["score"] * 0.75)
    assert on["Travis Kelce"]["availability"] < on["Saquon Barkley"]["availability"]


def test_the_sheet_is_read_again_at_the_start_of_a_draft_only() -> None:
    sheet = FakeSheet([])
    with client_with_sheet(sheet) as client:

        def suggest(picks: list[str]) -> int:
            return client.post(
                "/best-ball/playoff/suggestions", json={"platform": "DraftKings", "picks": picks}
            ).status_code

        suggest(["Patrick Mahomes"])
        assert sheet.loads == 1
        suggest([])
        assert sheet.loads == 2
        sheet.error = SheetLayoutError("ADP header is missing columns: ['Player']")
        assert suggest([]) == 200
        assert sheet.loads == 3


def test_draft_history_reloads_odds_that_are_half_a_day_old() -> None:
    loads = 0

    async def odds() -> Forecast:
        nonlocal loads
        loads += 1
        return await kc_phi_favored()

    with client_with_sheet(FakeSheet([]), odds=odds) as client:
        client.get("/best-ball/playoff/history")

    assert loads == 2


POD_PLAYERS = [f"Fixture Player {letter}" for letter in "ABCDEFGHIJKLMNOPQRSTUVWX"]


def round_two_client(rounds: dict[int, PlayoffRound], store: MemoryDraftStore) -> TestClient:
    """A finished draft whose 12 players are A to L; M to X make another roster."""
    sheet = FakeSheet([roster(["Fixture Player A"], "100000101")])
    sheet.draftkings = {
        normalize.player_name(name): PlayerInfo(
            name=name,
            position=("QB", "RB", "WR", "TE")[i % 4],
            nfl_team="KC" if i < 12 else "PHI",
            adp=float(i + 1),
        )
        for i, name in enumerate(POD_PLAYERS)
    }
    picks = [
        LivePick(
            overall=snake_pick(number, 1),
            round=number,
            name=name,
            nfl_team="",
            drafter="me",
            mine=True,
        )
        for number, name in enumerate(POD_PLAYERS[:12], start=1)
    ]
    draft = LiveDraft(state="Completed", next_pick_deadline=None, picks=picks, my_upcoming_picks=[])
    store.record_load(
        DraftLoad(contest_key="100000101", fetched_at=FETCHED_AT, draft=draft, ownership={})
    )
    return client_with_sheet(sheet, store, odds=kc_phi_favored, rounds=rounds)


def divisional_round(left: float) -> dict[int, PlayoffRound]:
    matchups = [("KC", "PHI"), ("BUF", "MIA"), ("DET", "GB"), ("SF", "LAR")]
    games = [LiveGame(Game(week=2, home=home, away=away), left) for home, away in matchups]
    line = StatLine(
        name="Fixture Player A", position="QB", team="KC", week=2, stats={"rush_yd": 100.0}
    )
    return {2: PlayoffRound(2, games, [line] if left < 1 else [])}


def test_a_pasted_round_two_pod_is_simulated_then_scored() -> None:
    store = MemoryDraftStore()
    url = "/best-ball/playoff/history/100000101/rounds"
    body = {"round": 2, "advancing": 1, "text": "\n".join(POD_PLAYERS)}

    with round_two_client(divisional_round(1.0), store) as client:
        saved = client.post(url, json=body)
        [before] = client.get("/best-ball/playoff/history").json()["drafts"][0]["later"]
    with round_two_client(divisional_round(0.0), store) as client:
        [after] = client.get("/best-ball/playoff/history").json()["drafts"][0]["later"]

    assert saved.json() == {"rosters": 2, "included_yours": True, "unmatched": []}
    assert (before["name"], before["pod_size"], before["score"]) == ("Divisional", 2, None)
    assert 0 < before["pod_win"] < 1
    assert before["pod"][0]["mine"] is True
    assert before["pod"][0]["players_left"] == 12
    assert after["pod_win"] == 1
    assert after["score"]["points"] == 13.0
    assert after["score"]["finished"] is True


def test_a_round_two_pod_waits_until_every_game_is_set() -> None:
    store = MemoryDraftStore()
    partly = {2: PlayoffRound(2, divisional_round(1.0)[2].games[:3])}

    with round_two_client(partly, store) as client:
        client.post(
            "/best-ball/playoff/history/100000101/rounds",
            json={"round": 2, "text": "\n".join(POD_PLAYERS[12:])},
        )
        [later] = client.get("/best-ball/playoff/history").json()["drafts"][0]["later"]

    assert later["pod_size"] == 2
    assert later["pod_win"] is None
    assert later["score"] is None


@pytest.mark.parametrize(
    ("contest_key", "body", "status_code", "detail"),
    [
        ("999", {"text": "x"}, 404, "playoff sheet"),
        ("100000101", {"text": "Fixture Player A"}, 422, "Found 1 players"),
        ("100000101", {"text": "\n".join(POD_PLAYERS), "advancing": 2}, 422, "too few"),
    ],
)
def test_a_round_two_pod_that_cannot_be_right_is_refused(
    contest_key: str, body: dict[str, Any], status_code: int, detail: str
) -> None:
    store = MemoryDraftStore()

    with round_two_client({}, store) as client:
        response = client.post(
            f"/best-ball/playoff/history/{contest_key}/rounds", json={"round": 2, **body}
        )

    assert response.status_code == status_code
    assert detail in response.json()["detail"]
    assert store.round_pods() == {}
