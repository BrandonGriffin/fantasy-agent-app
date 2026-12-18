import json
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from pathlib import Path

from fantasy_api.best_ball.league_store import (
    LIVE_CONTESTS_KEY,
    contests_key,
    create_schema,
    league_key,
)

ME = "fixture-me"
FETCHED_MS = 1795544979454


def write_league(
    path: Path,
    league_id: int,
    totals: Sequence[tuple[str, float]],
    weekly: Mapping[str, Sequence[float]],
    *,
    weeks_total: int = 14,
    contest_name: str = "NFL Best Ball $5 Fixture (Tournament)",
    advancing_spots: int = 2,
    my_odds: Sequence[tuple[int, float]] = (),
    season: int = 2026,
    round_number: int = 1,
) -> None:
    """A league stored the way the old app saves one: standings ranked by points, every week."""
    create_schema(path)
    ranked = sorted(totals, key=lambda team: -team[1])
    leaderboard = {
        "Leaderboard": [
            {
                "UserName": user,
                "FantasyPoints": points,
                "Rank": rank,
                "MegaContestKey": str(league_id),
            }
            for rank, (user, points) in enumerate(ranked, start=1)
        ]
    }
    finalized = max((len(points) for points in weekly.values()), default=0)
    contests = {
        "FinalizedContestsCount": finalized,
        "Contests": [{"ContestId": league_id * 100 + week} for week in range(weeks_total)],
    }
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "INSERT INTO leagues"
            " (league_id, contest_name, season, league_size, advancing_spots, round)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (league_id, contest_name, season, len(totals), advancing_spots, round_number),
        )
        db.executemany(
            "INSERT INTO dk_responses VALUES (?, ?, ?)",
            [
                (league_key(league_id), json.dumps(leaderboard), FETCHED_MS),
                (contests_key(league_id), json.dumps(contests), FETCHED_MS),
            ],
        )
        db.executemany(
            "INSERT INTO weekly_scores VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (league_id, league_id * 100 + week, week, f"{user}-{league_id}", user, points, None)
                for user, scores in weekly.items()
                for week, points in enumerate(scores, start=1)
            ],
        )
        db.executemany(
            "INSERT INTO odds_history VALUES (?, ?, ?, ?)",
            [(league_id, week, ME, odds) for week, odds in my_odds],
        )


def write_live_contests(path: Path, contests: Sequence[dict[str, object]]) -> None:
    create_schema(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO dk_responses VALUES (?, ?, ?)",
            (LIVE_CONTESTS_KEY, json.dumps(list(contests)), FETCHED_MS),
        )


def set_weekly_ranks(path: Path, league_id: int, user: str, ranks: Sequence[int]) -> None:
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany(
            "UPDATE weekly_scores SET weekly_rank = ?"
            " WHERE league_id = ? AND user_name = ? AND week_number = ?",
            [(rank, league_id, user, week) for week, rank in enumerate(ranks, start=1)],
        )
