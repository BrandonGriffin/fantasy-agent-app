"""Pasted Underdog captures, kept in the best-ball database next to the DraftKings data.

Each paste updates what is already stored, keyed by Underdog's own ids, so pasting a page again
or pasting the pages in any order ends in the same state.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fantasy_api.best_ball.underdog import Capture, Pod, PodEntry, Round, Team

SCHEMA = """
CREATE TABLE IF NOT EXISTS ud_rounds (
    round_id        TEXT PRIMARY KEY,
    tournament_id   TEXT NOT NULL,
    tournament      TEXT NOT NULL,
    round_title     TEXT NOT NULL,
    status          TEXT NOT NULL,
    entry_style_id  TEXT,
    advancing_spots INTEGER,
    entries         INTEGER NOT NULL,
    payouts         REAL NOT NULL,
    captured_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ud_teams (
    draft_id       TEXT PRIMARY KEY,
    entry_id       TEXT NOT NULL,
    entry_style_id TEXT,
    title          TEXT NOT NULL,
    draft_type     TEXT,
    drafted_at     TEXT,
    place          INTEGER,
    points         REAL,
    payout         REAL NOT NULL,
    advancing      INTEGER NOT NULL,
    captured_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ud_pods (
    draft_id    TEXT PRIMARY KEY,
    entries     TEXT NOT NULL,
    captured_at TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class StoredUnderdog:
    rounds: list[Round]
    teams: list[Team]
    pods: dict[str, list[PodEntry]]
    captured_at: datetime | None


@contextmanager
def _db(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        yield db


def save_capture(path: Path, capture: Capture, now: datetime | None = None) -> None:
    stamp = (now or datetime.now(UTC)).isoformat()
    with _db(path) as db, db:
        db.executemany(
            "INSERT OR REPLACE INTO ud_rounds VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    row.round_id,
                    row.tournament_id,
                    row.tournament,
                    row.round_title,
                    row.status,
                    row.entry_style_id,
                    row.advancing_spots,
                    row.entries,
                    row.payouts,
                    stamp,
                )
                for row in capture.rounds
            ],
        )
        db.executemany(
            "INSERT OR REPLACE INTO ud_teams VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    team.draft_id,
                    team.entry_id,
                    team.entry_style_id,
                    team.title,
                    team.draft_type,
                    team.drafted_at.isoformat() if team.drafted_at else None,
                    team.place,
                    team.points,
                    team.payout,
                    int(team.advancing),
                    stamp,
                )
                for team in capture.teams
            ],
        )
        db.executemany(
            "INSERT OR REPLACE INTO ud_pods VALUES (?, ?, ?)",
            [(pod.draft_id, _pod_json(pod), stamp) for pod in capture.pods],
        )


def load(path: Path) -> StoredUnderdog:
    with _db(path) as db:
        rounds = [
            Round(*row[:9])
            for row in db.execute("SELECT * FROM ud_rounds ORDER BY tournament, round_id")
        ]
        teams = [
            Team(
                draft_id=draft_id,
                entry_id=entry_id,
                entry_style_id=entry_style_id,
                title=title,
                draft_type=draft_type,
                drafted_at=datetime.fromisoformat(drafted_at) if drafted_at else None,
                place=place,
                points=points,
                payout=payout,
                advancing=bool(advancing),
            )
            for (
                draft_id,
                entry_id,
                entry_style_id,
                title,
                draft_type,
                drafted_at,
                place,
                points,
                payout,
                advancing,
                _,
            ) in db.execute("SELECT * FROM ud_teams ORDER BY drafted_at, draft_id")
        ]
        pods = {
            draft_id: [PodEntry(**entry) for entry in json.loads(entries)]
            for draft_id, entries in db.execute("SELECT draft_id, entries FROM ud_pods")
        }
        [(latest,)] = db.execute(
            "SELECT max(captured_at) FROM"
            " (SELECT captured_at FROM ud_rounds UNION ALL SELECT captured_at FROM ud_teams"
            " UNION ALL SELECT captured_at FROM ud_pods)"
        )
    return StoredUnderdog(
        rounds=rounds,
        teams=teams,
        pods=pods,
        captured_at=datetime.fromisoformat(latest) if latest else None,
    )


def _pod_json(pod: Pod) -> str:
    return json.dumps(
        [
            {
                "entry_id": entry.entry_id,
                "place": entry.place,
                "points": entry.points,
                "advancing": entry.advancing,
            }
            for entry in pod.entries
        ]
    )
