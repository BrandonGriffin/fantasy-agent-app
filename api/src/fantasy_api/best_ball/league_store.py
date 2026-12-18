"""Best-ball league data kept in SQLite (BEST_BALL_DB).

The schema is the old app's bestball.db, so a copy of that file works as is: the league list,
every team's score for each finalized week, the advance odds as they stood after each week, and
the DraftKings responses the dashboard reads. Reading never calls DraftKings; only the sync script
writes here.
"""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS leagues (
    league_id       INTEGER PRIMARY KEY,
    contest_name    TEXT NOT NULL,
    season          INTEGER NOT NULL,
    league_size     INTEGER,
    advancing_spots INTEGER,
    round           INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS weekly_scores (
    league_id         INTEGER NOT NULL REFERENCES leagues(league_id),
    weekly_contest_id INTEGER NOT NULL,
    week_number       INTEGER NOT NULL,
    entry_key         TEXT NOT NULL,
    user_name         TEXT NOT NULL,
    points            REAL NOT NULL,
    weekly_rank       INTEGER,
    PRIMARY KEY (league_id, week_number, entry_key)
);

CREATE INDEX IF NOT EXISTS weekly_scores_contest ON weekly_scores (league_id, weekly_contest_id);

CREATE TABLE IF NOT EXISTS odds_history (
    league_id    INTEGER NOT NULL REFERENCES leagues(league_id),
    week_number  INTEGER NOT NULL,
    user_name    TEXT NOT NULL,
    advance_odds REAL NOT NULL,
    PRIMARY KEY (league_id, week_number, user_name)
);

CREATE TABLE IF NOT EXISTS dk_round_rosters (
    contest_id      INTEGER NOT NULL,
    entry_key       TEXT NOT NULL,
    round           INTEGER NOT NULL,
    entrants        INTEGER NOT NULL,
    player_name     TEXT NOT NULL,
    percent_drafted REAL NOT NULL,
    PRIMARY KEY (contest_id, player_name)
);

CREATE TABLE IF NOT EXISTS dk_round_opponents (
    contest_id      INTEGER NOT NULL,
    entry_key       TEXT NOT NULL,
    round           INTEGER NOT NULL,
    user_name       TEXT NOT NULL,
    player_name     TEXT NOT NULL,
    percent_drafted REAL NOT NULL,
    PRIMARY KEY (entry_key, player_name)
);

CREATE TABLE IF NOT EXISTS dk_responses (
    cache_key  TEXT PRIMARY KEY,
    body       TEXT NOT NULL,
    fetched_at INTEGER NOT NULL
);
"""

LIVE_CONTESTS_KEY = "live-contests"


def league_key(league_id: int) -> str:
    return f"league-{league_id}"


def contests_key(league_id: int) -> str:
    return f"contests-{league_id}"


def round_key(contest_id: int) -> str:
    return f"round-{contest_id}"


@dataclass(frozen=True)
class Standing:
    username: str
    points: float
    rank: int
    contest_key: str


@dataclass(frozen=True)
class WeekScore:
    week: int
    points: float
    rank: int | None


@dataclass(frozen=True)
class StoredLeague:
    league_id: int
    contest_name: str
    league_size: int
    advancing_spots: int
    standings: list[Standing]  # by rank; empty when DraftKings' standings were never saved
    weeks_total: int | None  # weeks in the format, from the saved weeks list
    weeks_finalized: int | None
    time_remaining: int | None  # player minutes left in the live week, from the live contests list
    default_time_remaining: int | None
    prize_won: float  # what DraftKings would pay me if the contest ended now
    scores: dict[str, list[WeekScore]] = field(default_factory=dict)  # username -> weeks, in order
    my_odds: list[tuple[int, float]] = field(default_factory=list)  # (week, odds), oldest first


@dataclass(frozen=True)
class SeasonData:
    season: int
    fetched_at: datetime | None  # when the live contests list was last pulled from DraftKings
    leagues: list[StoredLeague]


@dataclass(frozen=True)
class PodStanding:
    username: str
    points: float
    rank: int
    time_remaining: float | None
    max_time_remaining: float | None
    entry_key: str | None = None


@dataclass(frozen=True)
class RoundPod:
    contest_id: int
    contest_name: str
    entry_name: str | None
    entrants: int
    standings: list[PodStanding]
    fetched_at: datetime | None
    draft_group_id: int | None = None


@dataclass(frozen=True)
class TopWeek:
    username: str
    points: float
    week: int
    weekly_rank: int | None
    league_id: int
    contest_name: str
    league_size: int | None


def connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path)


def create_schema(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as db, db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        _add_round_column(db)


def _add_round_column(db: sqlite3.Connection) -> None:
    columns = {row[1] for row in db.execute("PRAGMA table_info(leagues)")}
    if "round" not in columns:
        db.execute("ALTER TABLE leagues ADD COLUMN round INTEGER NOT NULL DEFAULT 1")


def load_season(path: Path, username: str) -> SeasonData | None:
    """Everything the dashboard shows for the latest regular season, or None before any
    regular-season league is stored. Later playoff rounds are left out."""
    with closing(connect(path)) as db:
        [(season,)] = db.execute("SELECT max(season) FROM leagues WHERE round = 1").fetchall()
        if season is None:
            return None
        rows = db.execute(
            "SELECT league_id, contest_name, league_size, advancing_spots FROM leagues"
            " WHERE season = ? AND round = 1 ORDER BY league_id",
            (season,),
        ).fetchall()
        responses = {
            key: (json.loads(body), fetched_at)
            for key, body, fetched_at in db.execute(
                "SELECT cache_key, body, fetched_at FROM dk_responses"
            )
        }
        scores: dict[int, dict[str, list[WeekScore]]] = defaultdict(lambda: defaultdict(list))
        for league_id, user, week, points, rank in db.execute(
            "SELECT league_id, user_name, week_number, points, weekly_rank FROM weekly_scores"
            " JOIN leagues USING (league_id) WHERE season = ? AND round = 1"
            " ORDER BY week_number",
            (season,),
        ):
            scores[league_id][user].append(WeekScore(week=week, points=points, rank=rank))
        odds: dict[int, list[tuple[int, float]]] = defaultdict(list)
        for league_id, week, value in db.execute(
            "SELECT league_id, week_number, advance_odds FROM odds_history"
            " WHERE user_name = ? ORDER BY week_number",
            (username,),
        ):
            odds[league_id].append((week, value))

    live, live_fetched = responses.get(LIVE_CONTESTS_KEY, ([], None))
    live_by_id = {contest["ContestId"]: contest for contest in live or []}
    leagues = [
        _league(row, responses, live_by_id, dict(scores[row[0]]), odds[row[0]]) for row in rows
    ]
    fetched_at = datetime.fromtimestamp(live_fetched / 1000, UTC) if live_fetched else None
    return SeasonData(season=season, fetched_at=fetched_at, leagues=leagues)


def _league(
    row: tuple[int, str, int | None, int | None],
    responses: dict[str, tuple[Any, int]],
    live_by_id: dict[int, dict[str, Any]],
    scores: dict[str, list[WeekScore]],
    my_odds: list[tuple[int, float]],
) -> StoredLeague:
    league_id, contest_name, league_size, advancing_spots = row
    leaderboard = responses.get(league_key(league_id), ({}, 0))[0] or {}
    standings = sorted(
        (
            Standing(
                username=team["UserName"],
                points=float(team["FantasyPoints"]),
                rank=int(team["Rank"]),
                contest_key=str(team["MegaContestKey"]),
            )
            for team in leaderboard.get("Leaderboard") or []
        ),
        key=lambda standing: standing.rank,
    )
    weeks = responses.get(contests_key(league_id), ({}, 0))[0] or {}
    contests = weeks.get("Contests")
    live = live_by_id.get(league_id, {})
    return StoredLeague(
        league_id=league_id,
        contest_name=contest_name,
        league_size=league_size or len(standings),
        advancing_spots=advancing_spots or 2,
        standings=standings,
        weeks_total=len(contests) if contests else None,
        weeks_finalized=weeks.get("FinalizedContestsCount"),
        time_remaining=live.get("TimeRemaining"),
        default_time_remaining=live.get("DefaultTimeRemaining"),
        prize_won=float(live.get("TokensWon") or 0),
        scores=scores,
        my_odds=my_odds,
    )


def load_round(path: Path, draft_group_ids: Collection[int]) -> list[RoundPod]:
    """Every pod of a playoff round in the stored live contests list, with the live standings
    the last refresh saved. A pod whose leaderboard is missing or unreadable has no standings."""
    with closing(connect(path)) as db:
        responses = {
            key: (body, fetched_at)
            for key, body, fetched_at in db.execute(
                "SELECT cache_key, body, fetched_at FROM dk_responses"
                " WHERE cache_key = ? OR cache_key LIKE 'round-%'",
                (LIVE_CONTESTS_KEY,),
            )
        }
    live = json.loads(responses[LIVE_CONTESTS_KEY][0]) if LIVE_CONTESTS_KEY in responses else []
    pods = {
        int(contest["ContestId"]): contest
        for contest in live or []
        if contest.get("DraftGroupId") in draft_group_ids
    }
    return [
        _pod(pods[contest_id], responses.get(round_key(contest_id))) for contest_id in sorted(pods)
    ]


def _pod(contest: dict[str, Any], response: tuple[str, int] | None) -> RoundPod:
    standings = _pod_standings(response[0]) if response else []
    return RoundPod(
        contest_id=int(contest["ContestId"]),
        contest_name=contest.get("ContestName") or "",
        entry_name=_entry_name(contest.get("EntryName")),
        entrants=int(contest.get("NumberOfEntrants") or len(standings)),
        standings=standings,
        fetched_at=datetime.fromtimestamp(response[1] / 1000, UTC) if response else None,
        draft_group_id=int(contest["DraftGroupId"]) if contest.get("DraftGroupId") else None,
    )


def _pod_standings(body: str) -> list[PodStanding]:
    try:
        rows = json.loads(body)["leaderBoard"] or []
        standings = [
            PodStanding(
                username=row["userName"],
                points=float(row["fantasyPoints"]),
                rank=int(row["rank"]),
                time_remaining=_optional_float(row.get("timeRemaining")),
                max_time_remaining=_optional_float(row.get("maxTimeRemaining")),
                entry_key=str(row["entryKey"]) if row.get("entryKey") else None,
            )
            for row in rows
        ]
    except ValueError, TypeError, KeyError:
        return []
    return sorted(standings, key=lambda standing: standing.rank)


def _entry_name(value: Any) -> str | None:
    name = value.get("Name") if isinstance(value, dict) else value
    return name if isinstance(name, str) and name else None


def _optional_float(value: Any) -> float | None:
    return None if value is None else float(value)


def top_weeks(
    path: Path, *, limit: int, contest_name: str | None, username: str | None
) -> list[TopWeek]:
    """The best single weeks of the latest season, across every team in every stored league."""
    with closing(connect(path)) as db:
        rows = db.execute(
            "SELECT ws.user_name, ws.points, ws.week_number, ws.weekly_rank, ws.league_id,"
            " l.contest_name, l.league_size"
            " FROM weekly_scores ws JOIN leagues l USING (league_id)"
            " WHERE l.round = 1 AND l.season = (SELECT max(season) FROM leagues WHERE round = 1)"
            " AND (:contest IS NULL OR l.contest_name = :contest)"
            " AND (:user IS NULL OR ws.user_name = :user)"
            " ORDER BY ws.points DESC LIMIT :limit",
            {"contest": contest_name, "user": username, "limit": limit},
        ).fetchall()
    return [TopWeek(*row) for row in rows]


def signature(path: Path) -> tuple[int, int, int]:
    """Changes whenever a refresh or sync writes, so a cached dashboard knows it is stale."""
    with closing(connect(path)) as db:
        [(fetched,)] = db.execute("SELECT coalesce(max(fetched_at), 0) FROM dk_responses")
        [(weeks,)] = db.execute("SELECT count(*) FROM weekly_scores")
        [(odds,)] = db.execute("SELECT count(*) FROM odds_history")
    return fetched, weeks, odds


def save_responses(path: Path, responses: Sequence[tuple[str, str]], fetched_ms: int) -> None:
    with closing(connect(path)) as db, db:
        db.executemany(
            "INSERT OR REPLACE INTO dk_responses (cache_key, body, fetched_at) VALUES (?, ?, ?)",
            [(key, body, fetched_ms) for key, body in responses],
        )


def stored_response(path: Path, key: str) -> str | None:
    with closing(connect(path)) as db:
        row = db.execute("SELECT body FROM dk_responses WHERE cache_key = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def advancing_spots(path: Path, league_id: int) -> int | None:
    with closing(connect(path)) as db:
        row = db.execute(
            "SELECT advancing_spots FROM leagues WHERE league_id = ?", (league_id,)
        ).fetchone()
    return None if row is None else int(row[0] or 2)


def add_league(
    path: Path, league_id: int, contest_name: str, season: int, size: int, spots: int
) -> None:
    with closing(connect(path)) as db, db:
        db.execute(
            "INSERT OR IGNORE INTO leagues"
            " (league_id, contest_name, season, league_size, advancing_spots)"
            " VALUES (?, ?, ?, ?, ?)",
            (league_id, contest_name, season, size, spots),
        )


def stored_weeks(path: Path, league_id: int) -> set[int]:
    """The weekly contest IDs already stored for a league."""
    with closing(connect(path)) as db:
        rows = db.execute(
            "SELECT DISTINCT weekly_contest_id FROM weekly_scores WHERE league_id = ?",
            (league_id,),
        ).fetchall()
    return {int(row[0]) for row in rows}


def add_week(
    path: Path,
    league_id: int,
    weekly_contest_id: int,
    rows: Sequence[tuple[int, str, str, float, int | None]],
) -> None:
    """One finalized week, all teams together or none: (week, entry key, user, points, rank)."""
    with closing(connect(path)) as db, db:
        db.executemany(
            "INSERT OR IGNORE INTO weekly_scores"
            " (league_id, weekly_contest_id, week_number, entry_key, user_name, points,"
            " weekly_rank) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(league_id, weekly_contest_id, *row) for row in rows],
        )


def synced_week_numbers(path: Path, league_id: int) -> list[int]:
    with closing(connect(path)) as db:
        rows = db.execute(
            "SELECT DISTINCT week_number FROM weekly_scores WHERE league_id = ?"
            " ORDER BY week_number",
            (league_id,),
        ).fetchall()
    return [int(row[0]) for row in rows]


def odds_weeks(path: Path, league_id: int) -> set[int]:
    with closing(connect(path)) as db:
        rows = db.execute(
            "SELECT DISTINCT week_number FROM odds_history WHERE league_id = ?", (league_id,)
        ).fetchall()
    return {int(row[0]) for row in rows}


def scores_through_week(path: Path, league_id: int, week: int) -> dict[str, list[float]]:
    """Each team's weekly points up to and including `week`."""
    scores: dict[str, list[float]] = defaultdict(list)
    with closing(connect(path)) as db:
        for user, points in db.execute(
            "SELECT user_name, points FROM weekly_scores"
            " WHERE league_id = ? AND week_number <= ? ORDER BY week_number",
            (league_id, week),
        ):
            scores[user].append(points)
    return dict(scores)


def season_week_stats(path: Path, season: int, week: int) -> tuple[int, float, float]:
    """(team-weeks, mean, population variance) of every stored week up to `week` this season."""
    with closing(connect(path)) as db:
        [(count, mean, square)] = db.execute(
            "SELECT count(*), avg(points), avg(points * points) FROM weekly_scores"
            " JOIN leagues USING (league_id)"
            " WHERE season = ? AND round = 1 AND week_number <= ?",
            (season, week),
        ).fetchall()
    if not count:
        return 0, 0.0, 0.0
    return int(count), float(mean), max(float(square) - float(mean) ** 2, 0.0)


@dataclass(frozen=True)
class RoundRosterRow:
    contest_id: int
    entrants: int
    player_name: str
    percent_drafted: float


def stored_round_entry_keys(path: Path) -> set[str]:
    with closing(connect(path)) as db:
        rows = db.execute("SELECT DISTINCT entry_key FROM dk_round_rosters").fetchall()
    return {str(row[0]) for row in rows}


def save_round_roster(
    path: Path,
    contest_id: int,
    entry_key: str,
    round_number: int,
    entrants: int,
    players: Sequence[tuple[str, float]],
) -> None:
    """One entry's whole roster, replacing whatever was stored for its contest."""
    with closing(connect(path)) as db, db:
        db.execute("DELETE FROM dk_round_rosters WHERE contest_id = ?", (contest_id,))
        db.executemany(
            "INSERT INTO dk_round_rosters"
            " (contest_id, entry_key, round, entrants, player_name, percent_drafted)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [
                (contest_id, entry_key, round_number, entrants, name, percent)
                for name, percent in players
            ],
        )


def round_rosters(path: Path, round_number: int) -> list[RoundRosterRow]:
    with closing(connect(path)) as db:
        rows = db.execute(
            "SELECT contest_id, entrants, player_name, percent_drafted FROM dk_round_rosters"
            " WHERE round = ? ORDER BY contest_id, player_name",
            (round_number,),
        ).fetchall()
    return [RoundRosterRow(*row) for row in rows]


@dataclass(frozen=True)
class OpponentRosterRow:
    contest_id: int
    entry_key: str
    user_name: str
    player_name: str
    percent_drafted: float


def stored_opponent_entry_keys(path: Path) -> set[str]:
    with closing(connect(path)) as db:
        rows = db.execute("SELECT DISTINCT entry_key FROM dk_round_opponents").fetchall()
    return {str(row[0]) for row in rows}


def save_opponent_roster(
    path: Path,
    contest_id: int,
    entry_key: str,
    round_number: int,
    user_name: str,
    players: Sequence[tuple[str, float]],
) -> None:
    """One opponent entry's whole roster, replacing whatever was stored for that entry."""
    with closing(connect(path)) as db, db:
        db.execute("DELETE FROM dk_round_opponents WHERE entry_key = ?", (entry_key,))
        db.executemany(
            "INSERT INTO dk_round_opponents"
            " (contest_id, entry_key, round, user_name, player_name, percent_drafted)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [
                (contest_id, entry_key, round_number, user_name, name, percent)
                for name, percent in players
            ],
        )


def opponent_rosters(path: Path, round_number: int) -> list[OpponentRosterRow]:
    with closing(connect(path)) as db:
        rows = db.execute(
            "SELECT contest_id, entry_key, user_name, player_name, percent_drafted"
            " FROM dk_round_opponents WHERE round = ? ORDER BY contest_id, entry_key, player_name",
            (round_number,),
        ).fetchall()
    return [OpponentRosterRow(*row) for row in rows]


def add_week_odds(path: Path, league_id: int, week: int, odds: Mapping[str, float]) -> None:
    with closing(connect(path)) as db, db:
        db.executemany(
            "INSERT OR IGNORE INTO odds_history (league_id, week_number, user_name, advance_odds)"
            " VALUES (?, ?, ?, ?)",
            [(league_id, week, user, value) for user, value in odds.items()],
        )
