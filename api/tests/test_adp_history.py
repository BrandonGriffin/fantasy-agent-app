import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fantasy_api.best_ball.adp_cli import main
from fantasy_api.best_ball.adp_history import (
    MAX_CARRY,
    AdpList,
    AdpPrice,
    AdpTrend,
    expected_pick,
    is_new,
    lists_from_logs,
    trend_factor,
)
from fantasy_api.best_ball.adp_history import (
    trends as trends_in,
)
from fantasy_api.best_ball.draft_store import SqliteDraftStore, SuggestionLog
from fantasy_api.config import Settings

NOW = datetime(2026, 12, 28, 18, 0, tzinfo=UTC)


def adp_list(days_ago: float, adps: dict[str, float], *, complete: bool = True) -> AdpList:
    return AdpList(
        source="DraftKings",
        taken_at=NOW - timedelta(days=days_ago),
        prices={key: AdpPrice(key, "RB", "KC", adp) for key, adp in adps.items()},
        complete=complete,
    )


def trends(lists: list[AdpList]) -> dict[str, AdpTrend]:
    return trends_in(lists, draft_picks=72)


def test_a_list_is_new_only_when_an_adp_or_the_players_changed() -> None:
    last = adp_list(1, {"a": 10.0, "b": 20.0})

    assert is_new(last.prices, None)
    assert not is_new(dict(last.prices), last)
    assert is_new(adp_list(0, {"a": 9.5, "b": 20.0}).prices, last)
    assert is_new(adp_list(0, {"a": 10.0}).prices, last)
    assert not is_new({}, None)


def test_a_half_pasted_list_is_not_new() -> None:
    last = adp_list(1, {f"p{number}": float(number) for number in range(1, 11)})

    assert not is_new(adp_list(0, {f"p{number}": 1.0 for number in range(1, 5)}).prices, last)


def test_trends_measure_from_the_start_of_the_window_and_from_the_last_list() -> None:
    moved = trends(
        [
            adp_list(0, {"riser": 12.0, "faller": 47.0, "new": 60.0}),
            adp_list(20, {"riser": 60.0}),
            adp_list(13, {"riser": 33.0, "faller": 27.0}, complete=False),
            adp_list(1, {"riser": 12.5, "faller": 48.0}),
        ]
    )

    assert set(moved) == {"riser", "faller"}
    assert moved["riser"].rise == pytest.approx(21.0)
    assert moved["riser"].last_rise == pytest.approx(0.5)
    assert [point.adp for point in moved["riser"].history] == [33.0, 12.5, 12.0]
    assert moved["faller"].rise == pytest.approx(-20.0)
    assert moved["faller"].last_rise == pytest.approx(1.0)


def test_trends_fall_back_to_the_last_list_before_the_window_but_not_a_month_back() -> None:
    now = adp_list(0, {"a": 10.0})

    assert trends([adp_list(25, {"a": 20.0}), adp_list(20, {"a": 15.0}), now])["a"].rise == 5.0
    assert trends([adp_list(40, {"a": 20.0}), now]) == {}
    assert trends([adp_list(3, {"a": 20.0}, complete=False)]) == {}


def test_a_recovered_copy_of_the_latest_list_is_not_a_move() -> None:
    moved = trends(
        [
            adp_list(9, {"a": 30.0, "b": 8.0}, complete=False),
            adp_list(1, {"a": 20.0}, complete=False),
            adp_list(0, {"a": 20.0, "b": 9.0}),
        ]
    )

    assert moved["a"].last_rise == pytest.approx(10.0)
    assert len(moved["a"].history) == 2


def test_adps_past_the_last_pick_all_count_as_undrafted() -> None:
    moved = trends(
        [adp_list(2, {"never": 72.0, "now": 100.0}), adp_list(0, {"never": 100.0, "now": 62.0})]
    )

    assert moved["never"].rise == 0
    assert moved["now"].rise == pytest.approx(10.0)


def test_a_small_move_near_the_top_barely_counts() -> None:
    moved = trends([adp_list(2, {"star": 3.8}), adp_list(0, {"star": 1.8})])

    assert trend_factor(moved["star"], 0.25) == pytest.approx(1 + 0.25 * 2 / 12)


def test_the_factor_is_the_share_moved_times_the_weight() -> None:
    moved = trends(
        [
            adp_list(2, {"up": 40.0, "down": 20.0, "flat": 10.4}),
            adp_list(0, {"up": 20.0, "down": 40.0, "flat": 10.0}),
        ]
    )

    assert trend_factor(moved["up"], 0.25) == pytest.approx(1.125)
    assert trend_factor(moved["down"], 0.25) == pytest.approx(0.875)
    assert trend_factor(moved["flat"], 0.25) == 1.0
    assert trend_factor(moved["up"], 0) == 1.0
    assert trend_factor(None, 0.25) == 1.0


def test_the_expected_pick_carries_part_of_the_last_move() -> None:
    moved = trends(
        [
            adp_list(1, {"up": 30.0, "down": 20.0, "far": 90.0, "first": 3.0}),
            adp_list(0, {"up": 20.0, "down": 30.0, "far": 40.0, "first": 1.1}),
        ]
    )

    assert expected_pick(20.0, moved["up"]) == pytest.approx(18.0)
    assert expected_pick(30.0, moved["down"]) == pytest.approx(32.0)
    assert expected_pick(40.0, moved["far"]) == pytest.approx(40.0 - MAX_CARRY)
    assert expected_pick(1.1, moved["first"]) == 1.0
    assert expected_pick(20.0, None) == 20.0


def response(fetched_at: datetime, adps: dict[str, float | None]) -> str:
    return json.dumps(
        {
            "fetched_at": fetched_at.isoformat(),
            "suggestions": [
                {"name": name, "position": "RB", "nfl_team": "KC", "adp": adp}
                for name, adp in adps.items()
            ],
        }
    )


def test_logged_responses_merge_into_lists_until_an_adp_differs() -> None:
    day = timedelta(days=1)
    found = lists_from_logs(
        "DraftKings",
        [
            response(NOW, {"A Back": 5.0}),
            response(NOW - 3 * day, {"A Back": 9.0, "No Adp": None}),
            response(NOW - 2 * day, {"A Back": 9.0, "B Back": 12.0}),
        ],
    )

    assert [old.taken_at for old in found] == [NOW - 3 * day, NOW]
    assert [price.name for price in found[0].prices.values()] == ["A Back", "B Back"]
    assert not any(old.complete for old in found)


def test_the_backfill_adds_only_lists_older_than_the_first_saved(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "drafts.sqlite3"
    store = SqliteDraftStore(path)
    for days_ago, adp in ((5, 9.0), (0, 5.0)):
        read = NOW - timedelta(days=days_ago)
        store.log_suggestions(
            SuggestionLog(
                logged_at=read,
                platform="DraftKings",
                contest_key=None,
                roster_size=0,
                request="{}",
                response=response(read, {"A Back": adp}),
            )
        )
    store.save_adp_list(adp_list(1, {"abacklist": 6.0}))
    settings = Settings(_env_file=None, draft_db=path)

    assert main(settings) == 0
    assert "DraftKings: 1 past ADP lists added" in capsys.readouterr().out
    assert [old.complete for old in store.adp_lists("DraftKings")] == [False, True]
    assert main(settings) == 0
    assert len(store.adp_lists("DraftKings")) == 2


def test_the_backfill_needs_a_database(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(Settings(_env_file=None)) == 2
    assert "DRAFT_DB" in capsys.readouterr().err
