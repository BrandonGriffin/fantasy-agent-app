import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from league_db import FETCHED_MS, ME, write_league, write_live_contests

from fantasy_api.best_ball import league_store

OLD_LEAGUES = """
CREATE TABLE leagues (
    league_id       INTEGER PRIMARY KEY,
    contest_name    TEXT NOT NULL,
    season          INTEGER NOT NULL,
    league_size     INTEGER,
    advancing_spots INTEGER
);
"""


def test_an_old_database_gains_a_round_column_and_keeps_its_leagues(tmp_path: Path) -> None:
    db_path = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript(OLD_LEAGUES)
        db.execute("INSERT INTO leagues VALUES (1, 'Fixture (Tournament)', 2026, 12, 2)")

    league_store.create_schema(db_path)
    league_store.create_schema(db_path)

    with closing(sqlite3.connect(db_path)) as db:
        rows = db.execute("SELECT league_id, contest_name, round FROM leagues").fetchall()
    assert rows == [(1, "Fixture (Tournament)", 1)]


def test_a_new_league_is_round_one_unless_told_otherwise(tmp_path: Path) -> None:
    db_path = tmp_path / "new.sqlite3"
    league_store.create_schema(db_path)
    league_store.add_league(db_path, 7, "Fixture (Tournament)", 2026, 12, 2)

    with closing(sqlite3.connect(db_path)) as db:
        [(round_number,)] = db.execute("SELECT round FROM leagues").fetchall()
    assert round_number == 1


def write_both_rounds(db_path: Path) -> None:
    write_league(
        db_path, 1, [(ME, 270.0), ("user01", 250.0)], {ME: [150.0, 120.0], "user01": [130.0, 120.0]}
    )
    write_league(
        db_path,
        2,
        [(ME, 90.0), ("user02", 60.0)],
        {ME: [90.0], "user02": [60.0]},
        round_number=2,
    )


def test_the_season_only_holds_regular_season_leagues(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    write_both_rounds(db_path)

    season = league_store.load_season(db_path, ME)

    assert season is not None
    assert [league.league_id for league in season.leagues] == [1]


def test_a_later_round_in_a_new_season_does_not_hide_the_regular_season(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    write_league(db_path, 1, [(ME, 150.0)], {ME: [150.0]}, season=2026)
    write_league(db_path, 2, [(ME, 90.0)], {ME: [90.0]}, season=2027, round_number=2)

    season = league_store.load_season(db_path, ME)

    assert season is not None
    assert season.season == 2026


def test_top_weeks_leave_out_later_rounds(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    write_both_rounds(db_path)

    weeks = league_store.top_weeks(db_path, limit=10, contest_name=None, username=None)

    assert {week.league_id for week in weeks} == {1}


def test_week_stats_leave_out_later_rounds(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    write_both_rounds(db_path)

    count, mean, _ = league_store.season_week_stats(db_path, 2026, 1)

    assert (count, mean) == (2, 140.0)


ROUND_TWO = 900002
POD_ROWS = [
    {
        "userName": "user01",
        "entryKey": "e-user01",
        "fantasyPoints": 65.14,
        "rank": 1,
        "timeRemaining": 1079.0,
        "maxTimeRemaining": 1200,
    },
    {
        "userName": ME,
        "entryKey": "e-me",
        "fantasyPoints": 50.94,
        "rank": 2,
        "timeRemaining": 1038.7,
        "maxTimeRemaining": 1200,
    },
    {
        "userName": "user02",
        "fantasyPoints": 0,
        "rank": 3,
        "timeRemaining": 1200,
        "maxTimeRemaining": 1200,
    },
]


def live_pod(
    contest_id: int, *, draft_group: int = ROUND_TWO, entrants: int = 6
) -> dict[str, object]:
    return {
        "ContestId": contest_id,
        "ContestName": f"Fixture Round 2 Pod {contest_id}",
        "DraftGroupId": draft_group,
        "NumberOfEntrants": entrants,
        "EntryName": {"Name": f"Fixture Picks {contest_id}", "IsDefault": True},
    }


def save_pod(db_path: Path, contest_id: int, body: str) -> None:
    league_store.save_responses(db_path, [(league_store.round_key(contest_id), body)], FETCHED_MS)


def test_a_round_holds_each_pods_live_standings_in_rank_order(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    write_live_contests(db_path, [live_pod(202), live_pod(202), live_pod(303, draft_group=1)])
    save_pod(db_path, 202, json.dumps({"leaderBoard": list(reversed(POD_ROWS))}))

    [pod] = league_store.load_round(db_path, [ROUND_TWO])

    assert (pod.contest_id, pod.contest_name, pod.entrants) == (202, "Fixture Round 2 Pod 202", 6)
    assert pod.entry_name == "Fixture Picks 202"
    assert pod.fetched_at == datetime.fromtimestamp(FETCHED_MS / 1000, UTC)
    assert [(s.rank, s.username, s.points) for s in pod.standings] == [
        (1, "user01", 65.14),
        (2, ME, 50.94),
        (3, "user02", 0.0),
    ]
    assert pod.draft_group_id == ROUND_TWO
    assert [s.entry_key for s in pod.standings] == ["e-user01", "e-me", None]
    assert (pod.standings[1].time_remaining, pod.standings[1].max_time_remaining) == (
        1038.7,
        1200.0,
    )


def test_a_pod_without_a_stored_leaderboard_has_no_standings(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    write_live_contests(db_path, [live_pod(202)])

    [pod] = league_store.load_round(db_path, [ROUND_TWO])

    assert pod.standings == []
    assert pod.fetched_at is None


def test_an_unreadable_pod_leaderboard_has_no_standings(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    write_live_contests(db_path, [live_pod(202), live_pod(203)])
    save_pod(db_path, 202, "<html>not json</html>")
    save_pod(db_path, 203, json.dumps({"leaderBoard": [{"userName": ME}]}))

    pods = league_store.load_round(db_path, [ROUND_TWO])

    assert [pod.standings for pod in pods] == [[], []]


def test_a_round_is_empty_before_any_contest_list_is_stored(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    league_store.create_schema(db_path)

    assert league_store.load_round(db_path, [ROUND_TWO]) == []


def test_opponent_rosters_are_stored_once_per_entry(tmp_path: Path) -> None:
    db_path = tmp_path / "bestball.sqlite3"
    league_store.create_schema(db_path)

    league_store.save_opponent_roster(
        db_path, 202, "e-user01", 2, "user01", [("Brock Purdy", 33.33), ("Tee Higgins", 66.67)]
    )
    league_store.save_opponent_roster(
        db_path, 202, "e-user01", 2, "user01", [("Brock Purdy", 33.33)]
    )
    league_store.save_opponent_roster(db_path, 303, "e-user02", 3, "user02", [("Puka Nacua", 8.33)])

    assert league_store.stored_opponent_entry_keys(db_path) == {"e-user01", "e-user02"}
    assert league_store.opponent_rosters(db_path, 2) == [
        league_store.OpponentRosterRow(202, "e-user01", "user01", "Brock Purdy", 33.33)
    ]
