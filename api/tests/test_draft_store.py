import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fantasy_api.best_ball.adp_history import AdpList, AdpPrice
from fantasy_api.best_ball.draft_store import (
    DraftLoad,
    DraftStore,
    FieldOwnership,
    MemoryDraftStore,
    PodWinSnapshot,
    SqliteDraftStore,
    SuggestionLog,
    UnderdogBoard,
)
from fantasy_api.best_ball.models import LiveDraft, LivePick
from fantasy_api.best_ball.ownership import OwnershipSnapshot
from fantasy_api.best_ball.round_pods import RoundPod

EARLY = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 1, 18, 5, tzinfo=UTC)


def pick(overall: int, name: str, *, mine: bool = False) -> LivePick:
    return LivePick(
        overall=overall,
        round=(overall - 1) // 6 + 1,
        name=name,
        nfl_team="KC",
        drafter="fixture-me" if mine else "user01",
        mine=mine,
    )


def load(
    contest_key: str,
    fetched_at: datetime,
    picks: list[LivePick],
    ownership: dict[str, float],
    state: str = "InProgress",
) -> DraftLoad:
    draft = LiveDraft(state=state, next_pick_deadline=None, picks=picks, my_upcoming_picks=[])
    return DraftLoad(
        contest_key=contest_key, fetched_at=fetched_at, draft=draft, ownership=ownership
    )


def sqlite_store(tmp_path: Path) -> DraftStore:
    return SqliteDraftStore(tmp_path / "drafts.sqlite3")


def memory_store(tmp_path: Path) -> DraftStore:
    return MemoryDraftStore()


def suggestion_log(roster_size: int, logged_at: datetime = EARLY) -> SuggestionLog:
    return SuggestionLog(
        logged_at=logged_at,
        platform="DraftKings",
        contest_key="100000101",
        roster_size=roster_size,
        request='{"picks": []}',
        response='{"suggestions": []}',
    )


STORES = [pytest.param(memory_store, id="memory"), pytest.param(sqlite_store, id="sqlite")]
type StoreFactory = Callable[[Path], DraftStore]


@pytest.mark.parametrize("new_store", STORES)
def test_a_new_store_has_no_ownership(new_store: StoreFactory, tmp_path: Path) -> None:
    assert new_store(tmp_path).latest_ownership() is None


@pytest.mark.parametrize("new_store", STORES)
def test_latest_ownership_is_from_the_most_recent_load(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    store.record_load(load("100000101", EARLY, [], {"Josh Allen": 12.5}))
    store.record_load(load("100000102", LATER, [], {"Josh Allen": 14.0, "Puka Nacua": 3.25}))

    assert store.latest_ownership() == OwnershipSnapshot(
        contest_key="100000102",
        fetched_at=LATER,
        by_name={"Josh Allen": 14.0, "Puka Nacua": 3.25},
    )


@pytest.mark.parametrize("new_store", STORES)
def test_a_load_without_ownership_keeps_the_previous_snapshot(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    store.record_load(load("100000101", EARLY, [], {"Josh Allen": 12.5}))
    store.record_load(load("100000102", LATER, [], {}))

    snapshot = store.latest_ownership()
    assert snapshot is not None
    assert snapshot.contest_key == "100000101"


@pytest.mark.parametrize("new_store", STORES)
def test_draft_states_are_from_each_drafts_latest_load(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    store.record_load(load("100000101", EARLY, [], {}))
    store.record_load(load("100000102", EARLY, [], {}, state="Live"))
    store.record_load(load("100000101", LATER, [], {}, state="Completed"))

    assert store.draft_states() == {"100000101": "Completed", "100000102": "Live"}


@pytest.mark.parametrize("new_store", STORES)
def test_field_ownership_is_the_share_of_finished_drafts_a_player_went_in(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    allen, nacua, kelce = pick(1, "Josh Allen"), pick(2, "Puka Nacua"), pick(3, "Travis Kelce")
    store.record_load(load("100000101", EARLY, [allen, nacua], {}, state="Completed"))
    store.record_load(load("100000102", EARLY, [allen, kelce], {}, state="Completed"))
    store.record_load(load("100000103", EARLY, [kelce], {}, state="InProgress"))

    field = store.field_ownership()

    assert field.drafts == 2
    assert field.by_name == {"Josh Allen": 1.0, "Puka Nacua": 0.5, "Travis Kelce": 0.5}


@pytest.mark.parametrize("new_store", STORES)
def test_field_ownership_uses_each_drafts_latest_board(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    store.record_load(load("100000101", EARLY, [pick(1, "Josh Allen")], {}, state="Live"))
    store.record_load(
        load(
            "100000101",
            LATER,
            [pick(1, "Josh Allen"), pick(2, "Puka Nacua")],
            {},
            state="Completed",
        )
    )

    assert store.field_ownership() == FieldOwnership(
        drafts=1, by_name={"Josh Allen": 1.0, "Puka Nacua": 1.0}
    )


@pytest.mark.parametrize("new_store", STORES)
def test_field_ownership_is_empty_before_a_draft_finishes(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    store.record_load(load("100000101", EARLY, [pick(1, "Josh Allen")], {}))

    assert store.field_ownership() == FieldOwnership(drafts=0, by_name={})


def test_sqlite_ownership_survives_reopening(tmp_path: Path) -> None:
    path = tmp_path / "drafts.sqlite3"
    SqliteDraftStore(path).record_load(load("100000101", EARLY, [], {"Josh Allen": 12.5}))

    assert SqliteDraftStore(path).latest_ownership() == OwnershipSnapshot(
        contest_key="100000101", fetched_at=EARLY, by_name={"Josh Allen": 12.5}
    )


def test_sqlite_keeps_one_row_per_pick_across_refreshes(tmp_path: Path) -> None:
    path = tmp_path / "drafts.sqlite3"
    store = SqliteDraftStore(path)
    store.record_load(load("100000101", EARLY, [pick(1, "Josh Allen", mine=True)], {}))
    store.record_load(
        load(
            "100000101",
            LATER,
            [pick(1, "Josh Allen", mine=True), pick(2, "Puka Nacua")],
            {},
        )
    )

    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT contest_key, overall, round, player, nfl_team, drafter, mine "
            "FROM picks ORDER BY overall"
        ).fetchall()
    assert rows == [
        ("100000101", 1, 1, "Josh Allen", "KC", "fixture-me", 1),
        ("100000101", 2, 1, "Puka Nacua", "KC", "user01", 0),
    ]


def test_sqlite_keeps_every_ownership_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "drafts.sqlite3"
    store = SqliteDraftStore(path)
    store.record_load(load("100000101", EARLY, [], {"Josh Allen": 12.5}))
    store.record_load(load("100000101", LATER, [], {"Josh Allen": 13.0}))

    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT l.fetched_at, o.draft_percentage FROM ownership o "
            "JOIN draft_loads l ON l.id = o.load_id ORDER BY l.id"
        ).fetchall()
    assert rows == [(EARLY.isoformat(), 12.5), (LATER.isoformat(), 13.0)]


def test_sqlite_creates_the_database_folder(tmp_path: Path) -> None:
    path = tmp_path / "data" / "drafts.sqlite3"

    SqliteDraftStore(path)

    assert path.exists()


@pytest.mark.parametrize("new_store", STORES)
def test_suggestion_logs_come_back_oldest_first(new_store: StoreFactory, tmp_path: Path) -> None:
    store = new_store(tmp_path)
    store.log_suggestions(suggestion_log(0))
    store.log_suggestions(suggestion_log(1, LATER))

    assert store.suggestion_logs() == [suggestion_log(0), suggestion_log(1, LATER)]


def test_sqlite_keeps_suggestion_logs_across_restarts(tmp_path: Path) -> None:
    path = tmp_path / "drafts.sqlite3"
    SqliteDraftStore(path).log_suggestions(suggestion_log(2))

    assert SqliteDraftStore(path).suggestion_logs() == [suggestion_log(2)]


def test_sqlite_adds_the_suggestion_log_to_an_older_database(tmp_path: Path) -> None:
    path = tmp_path / "drafts.sqlite3"
    SqliteDraftStore(path)
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE suggestion_log")
        db.execute("PRAGMA user_version = 1")

    store = SqliteDraftStore(path)
    store.log_suggestions(suggestion_log(0))

    assert store.suggestion_logs() == [suggestion_log(0)]


def test_a_failed_suggestion_log_write_is_dropped_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "drafts.sqlite3"
    store = SqliteDraftStore(path)
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE suggestion_log")

    store.log_suggestions(suggestion_log(0))

    assert "could not save a suggestion log" in caplog.text


@pytest.mark.parametrize("new_store", STORES)
def test_finished_picks_come_only_from_finished_drafts(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    done = [pick(1, "Josh Allen", mine=True), pick(2, "Puka Nacua")]
    store.record_load(load("100000101", EARLY, done, {}, state="Completed"))
    store.record_load(load("100000102", EARLY, [pick(1, "Bijan Robinson")], {}))

    assert store.finished_picks() == [("Josh Allen", 1), ("Puka Nacua", 2)]


@pytest.mark.parametrize("new_store", STORES)
def test_contest_picks_are_a_drafts_latest_board_in_pick_order(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    store.record_load(load("100000101", EARLY, [pick(1, "Josh Allen", mine=True)], {}))
    later = [pick(2, "Puka Nacua"), pick(1, "Josh Allen", mine=True)]
    store.record_load(load("100000101", LATER, later, {}))
    store.record_load(load("100000102", LATER, [pick(1, "Bijan Robinson")], {}))

    assert store.contest_picks("100000101") == [
        pick(1, "Josh Allen", mine=True),
        pick(2, "Puka Nacua"),
    ]
    assert store.contest_picks("100000999") == []


@pytest.mark.parametrize("new_store", STORES)
def test_my_picks_are_each_drafts_picks_of_mine_in_pick_order(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    first = [pick(12, "Puka Nacua", mine=True), pick(1, "Josh Allen", mine=True), pick(2, "X")]
    store.record_load(load("100000101", EARLY, first, {}))
    store.record_load(load("100000102", EARLY, [pick(1, "Bijan Robinson")], {}))
    store.record_load(load("100000103", EARLY, [pick(3, "Ja'Marr Chase", mine=True)], {}))

    assert store.my_picks() == {
        "100000101": [pick(1, "Josh Allen", mine=True), pick(12, "Puka Nacua", mine=True)],
        "100000103": [pick(3, "Ja'Marr Chase", mine=True)],
    }


@pytest.mark.parametrize("new_store", STORES)
def test_the_first_pod_win_snapshot_of_a_draft_is_kept(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    first = PodWinSnapshot(taken_at=EARLY, pod_win=0.25)

    store.save_pod_win_snapshot("100000101", first)
    store.save_pod_win_snapshot("100000101", PodWinSnapshot(taken_at=LATER, pod_win=0.1))

    assert store.pod_win_snapshots() == {"100000101": first}


def underdog_board(saved_at: datetime, picks: list[LivePick], seat: int = 2) -> UnderdogBoard:
    return UnderdogBoard(
        draft_id="0a1b2c3d-0000-4000-8000-00000000abcd",
        saved_at=saved_at,
        teams=6,
        seat=seat,
        advancing=2,
        picks=picks,
    )


def board_pick(overall: int, name: str, *, mine: bool = False) -> LivePick:
    return LivePick(
        overall=overall,
        round=(overall - 1) // 6 + 1,
        name=name,
        nfl_team="KC",
        drafter="",
        mine=mine,
    )


@pytest.mark.parametrize("new_store", STORES)
def test_a_repasted_underdog_board_replaces_the_one_saved(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    store.save_underdog_board(underdog_board(EARLY, [board_pick(2, "Patrick Mahomes", mine=True)]))
    later = underdog_board(
        LATER,
        [
            board_pick(11, "Travis Kelce", mine=True),
            board_pick(1, "Christian McCaffrey"),
            board_pick(2, "Patrick Mahomes", mine=True),
        ],
    )

    store.save_underdog_board(later)

    assert store.underdog_boards() == {later.draft_id: later}
    assert [pick.overall for pick in later.picks] == [1, 2, 11]


def test_underdog_boards_stay_out_of_the_draftkings_numbers(tmp_path: Path) -> None:
    store = SqliteDraftStore(tmp_path / "drafts.sqlite3")
    store.save_underdog_board(underdog_board(EARLY, [board_pick(2, "Patrick Mahomes", mine=True)]))

    reopened = SqliteDraftStore(tmp_path / "drafts.sqlite3")

    assert list(reopened.underdog_boards()) == ["0a1b2c3d-0000-4000-8000-00000000abcd"]
    assert reopened.my_picks() == {}
    assert reopened.draft_states() == {}


@pytest.mark.parametrize("new_store", STORES)
def test_adp_lists_come_back_by_site_oldest_first(new_store: StoreFactory, tmp_path: Path) -> None:
    store = new_store(tmp_path)
    prices = {"patrickmahomes": AdpPrice("Patrick Mahomes", "QB", "KC", 12.5)}
    late = AdpList("DraftKings", LATER, prices)
    early = AdpList("DraftKings", EARLY, prices, complete=False)
    other = AdpList("Underdog", EARLY, prices)

    for saved in (late, early, other, AdpList("DraftKings", LATER, {})):
        store.save_adp_list(saved)

    assert store.adp_lists("DraftKings") == [early, late]
    assert store.adp_lists("DraftKings", since=LATER) == [late]
    assert store.adp_lists("Underdog") == [other]


@pytest.mark.parametrize("new_store", STORES)
def test_round_pods_come_back_by_draft_and_a_repaste_replaces_one(
    new_store: StoreFactory, tmp_path: Path
) -> None:
    store = new_store(tmp_path)
    mine, other = ["Patrick Mahomes", "Travis Kelce"], ["Josh Allen", "James Cook"]
    divisional = RoundPod("100000101", 2, LATER, 1, [mine, other])
    conference = RoundPod("100000101", 3, LATER, 2, [mine, other, other])

    store.save_round_pod(conference)
    store.save_round_pod(RoundPod("100000101", 2, EARLY, 2, [mine, other, other]))
    store.save_round_pod(divisional)

    assert store.round_pods() == {"100000101": [divisional, conference]}
