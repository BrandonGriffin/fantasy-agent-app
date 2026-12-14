"""Drafters contest lists the user copied out of their own browser and pasted into the app.

The app never calls Drafters. Drafters has no advancement round: a team counts as advancing in a
week while it sits in the paid places. Usernames, team names and user ids are dropped here, before
anything is stored.
"""

import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from fantasy_api.best_ball.underdog import json_bodies

NAME_NOISE = re.compile(r"\bNFL\s+|\s+Best Ball Championship\b", re.IGNORECASE)

SCHEMA = """
CREATE TABLE IF NOT EXISTS drafters_entries (
    league_id    INTEGER PRIMARY KEY,
    tournament   TEXT NOT NULL,
    tour_code    TEXT,
    lg_code      TEXT,
    fee          REAL,
    place        INTEGER,
    entrants     INTEGER,
    points       REAL,
    payout       REAL NOT NULL,
    updated_at   TEXT,
    captured_at  TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Entry:
    league_id: int
    tournament: str
    tour_code: str | None
    lg_code: str | None
    fee: float | None
    place: int | None
    entrants: int | None
    points: float | None
    payout: float
    updated_at: datetime | None


@dataclass(frozen=True)
class Capture:
    entries: list[Entry]
    unrecognized: int


class DraftersTournament(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    entries: int
    advancing: int
    payouts: float
    entrants: int | None
    best_place: int | None


class DraftersTeam(BaseModel):
    model_config = ConfigDict(frozen=True)

    league_id: int
    tournament: str
    place: int | None
    entrants: int | None
    points: float | None
    payout: float


class DraftersBoard(BaseModel):
    model_config = ConfigDict(frozen=True)

    captured_at: datetime | None
    updated_at: datetime | None
    tournaments: list[DraftersTournament]
    teams: list[DraftersTeam]


def parse_capture(text: str) -> Capture:
    entries: list[Entry] = []
    unrecognized = 0
    for body in json_bodies(text):
        if isinstance(body, dict) and isinstance(body.get("contests"), list):
            entries.extend(_entry(row) for row in body["contests"])
        else:
            unrecognized += 1
    return Capture(entries=entries, unrecognized=unrecognized)


def tournament_name(league_name: str) -> str:
    return " ".join(NAME_NOISE.sub(" ", league_name).split())


def _entry(row: dict[str, Any]) -> Entry:
    updated = row.get("updated_at")
    return Entry(
        league_id=int(row["league_id"]),
        tournament=tournament_name(str(row["lg_name"])),
        tour_code=row.get("tour_code"),
        lg_code=row.get("lg_code"),
        fee=_number(row.get("lg_fee")),
        place=_whole(row.get("tour_rank")),
        entrants=_whole(row.get("tour_entrants")),
        points=_number(row.get("team_total")),
        payout=_number(row.get("payout")) or 0.0,
        updated_at=datetime.fromtimestamp(updated / 1000, UTC)
        if isinstance(updated, int | float)
        else None,
    )


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _whole(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


@contextmanager
def _db(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        yield db


def save_capture(path: Path, capture: Capture, now: datetime | None = None) -> None:
    stamp = (now or datetime.now(UTC)).isoformat()
    with _db(path) as db, db:
        db.executemany(
            "INSERT OR REPLACE INTO drafters_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    entry.league_id,
                    entry.tournament,
                    entry.tour_code,
                    entry.lg_code,
                    entry.fee,
                    entry.place,
                    entry.entrants,
                    entry.points,
                    entry.payout,
                    entry.updated_at.isoformat() if entry.updated_at else None,
                    stamp,
                )
                for entry in capture.entries
            ],
        )


def load_board(path: Path) -> DraftersBoard:
    with _db(path) as db:
        rows = db.execute(
            "SELECT league_id, tournament, place, entrants, points, payout, updated_at, captured_at"
            " FROM drafters_entries ORDER BY tournament, place IS NULL, place, league_id"
        ).fetchall()
    teams = [
        DraftersTeam(
            league_id=league_id,
            tournament=tournament,
            place=place,
            entrants=entrants,
            points=points,
            payout=payout,
        )
        for league_id, tournament, place, entrants, points, payout, _, _ in rows
    ]
    tournaments = [
        _tournament(name, [team for team in teams if team.tournament == name])
        for name in sorted({team.tournament for team in teams})
    ]
    return DraftersBoard(
        captured_at=_latest(row[7] for row in rows),
        updated_at=_latest(row[6] for row in rows),
        tournaments=tournaments,
        teams=teams,
    )


def _tournament(name: str, teams: list[DraftersTeam]) -> DraftersTournament:
    places = [team.place for team in teams if team.place is not None]
    entrants = [team.entrants for team in teams if team.entrants is not None]
    return DraftersTournament(
        name=name,
        entries=len(teams),
        advancing=sum(team.payout > 0 for team in teams),
        payouts=sum(team.payout for team in teams),
        entrants=max(entrants) if entrants else None,
        best_place=min(places) if places else None,
    )


def _latest(stamps: Iterable[str | None]) -> datetime | None:
    present = [stamp for stamp in stamps if stamp]
    return datetime.fromisoformat(max(present)) if present else None
