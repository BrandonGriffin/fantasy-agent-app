"""Where loaded DraftKings drafts are kept: their picks and DraftKings' ownership numbers.

With DRAFT_DB set, every load goes into a SQLite file, so DK own % survives restarts and
the boards and ownership history build up for later analysis (running ownership across
pods, how ownership moves once the playoff field is set). Without it, only the latest
ownership snapshot is kept, in memory.

The SQLite store opens a connection per call. Calls are sub-millisecond local writes, so
they run on the event loop rather than in a thread, and a fresh connection sidesteps
sqlite3's rule that a connection stays on the thread that opened it.
"""

import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from fantasy_api.best_ball.models import LiveDraft
from fantasy_api.best_ball.ownership import OwnershipSnapshot
from fantasy_api.config import Settings

_SCHEMA_VERSION = 1
FINISHED = "Completed"  # DraftKings' draftLifecycleState for a draft with every pick made
_SCHEMA = """
CREATE TABLE IF NOT EXISTS draft_loads (
    id INTEGER PRIMARY KEY,
    contest_key TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ownership (
    load_id INTEGER NOT NULL REFERENCES draft_loads (id),
    player TEXT NOT NULL,
    draft_percentage REAL NOT NULL,
    PRIMARY KEY (load_id, player)
);
CREATE TABLE IF NOT EXISTS picks (
    contest_key TEXT NOT NULL,
    overall INTEGER NOT NULL,
    round INTEGER NOT NULL,
    player TEXT NOT NULL,
    nfl_team TEXT NOT NULL,
    drafter TEXT NOT NULL,
    mine INTEGER NOT NULL,
    PRIMARY KEY (contest_key, overall)
);
"""


@dataclass(frozen=True)
class DraftLoad:
    """One load of a draft room: its board and the draftPercentage numbers it carried."""

    contest_key: str
    fetched_at: datetime
    draft: LiveDraft
    ownership: dict[str, float]  # DraftKings display name -> draftPercentage


@dataclass(frozen=True)
class FieldOwnership:
    """How often each player went in the finished drafts loaded here, by anyone."""

    drafts: int
    by_name: dict[str, float]  # DraftKings display name -> share of those drafts, 0 to 1


class DraftStore(Protocol):
    def record_load(self, load: DraftLoad) -> None: ...

    def latest_ownership(self) -> OwnershipSnapshot | None: ...

    def draft_states(self) -> dict[str, str]:
        """Each loaded draft's state (Scheduled, Live, Completed...) as of its latest load."""
        ...

    def field_ownership(self) -> FieldOwnership: ...


class MemoryDraftStore:
    """Keeps only the latest ownership snapshot; lost when the API restarts."""

    def __init__(self) -> None:
        self._latest: OwnershipSnapshot | None = None
        self._boards: dict[str, tuple[str, frozenset[str]]] = {}  # contest -> state, players

    def record_load(self, load: DraftLoad) -> None:
        names = frozenset(pick.name for pick in load.draft.picks)
        self._boards[load.contest_key] = (load.draft.state, names)
        if load.ownership:
            self._latest = OwnershipSnapshot(
                contest_key=load.contest_key, fetched_at=load.fetched_at, by_name=load.ownership
            )

    def latest_ownership(self) -> OwnershipSnapshot | None:
        return self._latest

    def draft_states(self) -> dict[str, str]:
        return {contest: state for contest, (state, _) in self._boards.items()}

    def field_ownership(self) -> FieldOwnership:
        finished = [names for state, names in self._boards.values() if state == FINISHED]
        counts = Counter(name for names in finished for name in names)
        return FieldOwnership(
            drafts=len(finished),
            by_name={name: count / len(finished) for name, count in counts.items()},
        )


class SqliteDraftStore:
    """Keeps every load's ownership snapshot, and one row per pick made in each draft."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(_SCHEMA)
            db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")

    def record_load(self, load: DraftLoad) -> None:
        with closing(self._connect()) as db, db:
            cursor = db.execute(
                "INSERT INTO draft_loads (contest_key, fetched_at, state) VALUES (?, ?, ?)",
                (load.contest_key, load.fetched_at.isoformat(), load.draft.state),
            )
            db.executemany(
                "INSERT INTO ownership (load_id, player, draft_percentage) VALUES (?, ?, ?)",
                [(cursor.lastrowid, name, pct) for name, pct in load.ownership.items()],
            )
            db.executemany(
                "INSERT INTO picks (contest_key, overall, round, player, nfl_team, drafter, mine)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (contest_key, overall) DO UPDATE SET"
                " round = excluded.round, player = excluded.player,"
                " nfl_team = excluded.nfl_team, drafter = excluded.drafter,"
                " mine = excluded.mine",
                [
                    (
                        load.contest_key,
                        pick.overall,
                        pick.round,
                        pick.name,
                        pick.nfl_team,
                        pick.drafter,
                        pick.mine,
                    )
                    for pick in load.draft.picks
                ],
            )

    def latest_ownership(self) -> OwnershipSnapshot | None:
        with closing(self._connect()) as db:
            latest = db.execute(
                "SELECT id, contest_key, fetched_at FROM draft_loads"
                " WHERE EXISTS (SELECT 1 FROM ownership WHERE load_id = draft_loads.id)"
                " ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if latest is None:
                return None
            load_id, contest_key, fetched_at = latest
            rows = db.execute(
                "SELECT player, draft_percentage FROM ownership WHERE load_id = ?", (load_id,)
            ).fetchall()
        return OwnershipSnapshot(
            contest_key=contest_key,
            fetched_at=datetime.fromisoformat(fetched_at),
            by_name=dict(rows),
        )

    def draft_states(self) -> dict[str, str]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT contest_key, state FROM draft_loads"
                " WHERE id IN (SELECT max(id) FROM draft_loads GROUP BY contest_key)"
            ).fetchall()
        return dict(rows)

    def field_ownership(self) -> FieldOwnership:
        finished = (
            "SELECT contest_key FROM draft_loads"
            " WHERE id IN (SELECT max(id) FROM draft_loads GROUP BY contest_key)"
            " AND state = ?"
        )
        with closing(self._connect()) as db:
            [(drafts,)] = db.execute(f"SELECT count(*) FROM ({finished})", (FINISHED,))
            rows = db.execute(
                "SELECT player, count(DISTINCT contest_key) FROM picks"
                f" WHERE contest_key IN ({finished}) GROUP BY player",
                (FINISHED,),
            ).fetchall()
        return FieldOwnership(
            drafts=drafts, by_name={player: count / drafts for player, count in rows}
        )

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path)
        db.execute("PRAGMA foreign_keys = ON")
        return db


def draft_store(settings: Settings) -> DraftStore:
    """A SQLite store at DRAFT_DB, or an in-memory one when it isn't set."""
    if settings.draft_db is None:
        return MemoryDraftStore()
    return SqliteDraftStore(settings.draft_db)
