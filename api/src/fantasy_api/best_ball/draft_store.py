"""Where loaded DraftKings drafts are kept: their picks and DraftKings' ownership numbers.
Underdog draft boards you paste are kept apart, by draft ID, so they never mix into the
DraftKings numbers (field ownership, the ADP spread, your other drafts).

With DRAFT_DB set, every load goes into a SQLite file, so DK own % survives restarts and
the boards and ownership history build up for later analysis (running ownership across
pods, how ownership moves once the playoff field is set). Without it, only the latest
ownership snapshot is kept, in memory.

Each request for suggestions is logged with what came back, so a decision can later be
matched to the pick actually made and replayed with other settings once the playoffs
are played.

Your pods in later playoff rounds are kept by draft and round, without anyone's username.

Each new list of ADPs read from the sheet is kept too (see adp_history).

The SQLite store opens a connection per call. Calls are sub-millisecond local writes, so
they run on the event loop rather than in a thread, and a fresh connection sidesteps
sqlite3's rule that a connection stays on the thread that opened it.
"""

import logging
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from fantasy_api.best_ball.adp_history import AdpList, AdpPrice
from fantasy_api.best_ball.models import LiveDraft, LivePick
from fantasy_api.best_ball.ownership import OwnershipSnapshot
from fantasy_api.best_ball.pod import snake_slot
from fantasy_api.best_ball.round_pods import RoundPod
from fantasy_api.config import Settings

logger = logging.getLogger(__name__)

_SCHEMA_VERSION = 6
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
CREATE TABLE IF NOT EXISTS suggestion_log (
    id INTEGER PRIMARY KEY,
    logged_at TEXT NOT NULL,
    platform TEXT NOT NULL,
    contest_key TEXT,
    roster_size INTEGER NOT NULL,
    request TEXT NOT NULL,
    response TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS suggestion_log_by_draft
    ON suggestion_log (contest_key, roster_size);
CREATE TABLE IF NOT EXISTS pod_win_snapshots (
    contest_key TEXT PRIMARY KEY,
    taken_at TEXT NOT NULL,
    pod_win REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS underdog_boards (
    draft_id TEXT PRIMARY KEY,
    saved_at TEXT NOT NULL,
    teams INTEGER NOT NULL,
    seat INTEGER NOT NULL,
    advancing INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS underdog_board_picks (
    draft_id TEXT NOT NULL REFERENCES underdog_boards (draft_id),
    overall INTEGER NOT NULL,
    round INTEGER NOT NULL,
    player TEXT NOT NULL,
    nfl_team TEXT NOT NULL,
    PRIMARY KEY (draft_id, overall)
);
CREATE TABLE IF NOT EXISTS round_pods (
    contest_key TEXT NOT NULL,
    round INTEGER NOT NULL,
    saved_at TEXT NOT NULL,
    advancing INTEGER NOT NULL,
    PRIMARY KEY (contest_key, round)
);
CREATE TABLE IF NOT EXISTS round_pod_players (
    contest_key TEXT NOT NULL,
    round INTEGER NOT NULL,
    roster INTEGER NOT NULL,
    place INTEGER NOT NULL,
    player TEXT NOT NULL,
    PRIMARY KEY (contest_key, round, roster, place)
);
CREATE TABLE IF NOT EXISTS adp_lists (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    taken_at TEXT NOT NULL,
    complete INTEGER NOT NULL,
    UNIQUE (source, taken_at)
);
CREATE TABLE IF NOT EXISTS adp_prices (
    list_id INTEGER NOT NULL REFERENCES adp_lists (id),
    player_key TEXT NOT NULL,
    player TEXT NOT NULL,
    position TEXT NOT NULL,
    nfl_team TEXT NOT NULL,
    adp REAL NOT NULL,
    PRIMARY KEY (list_id, player_key)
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


@dataclass(frozen=True)
class SuggestionLog:
    """One request for suggestions and the response it got, both as JSON."""

    logged_at: datetime
    platform: str
    contest_key: str | None  # the DraftKings draft it was for, when loaded from one
    roster_size: int  # your picks so far; the pick being decided is the next one
    request: str
    response: str


@dataclass(frozen=True)
class PodWinSnapshot:
    """Your roster's chance to win its pod, as it stood once your last pick was in."""

    taken_at: datetime
    pod_win: float


@dataclass(frozen=True)
class UnderdogBoard:
    """An Underdog draft's board as last pasted: every pick made, and your seat in it."""

    draft_id: str
    saved_at: datetime
    teams: int
    seat: int
    advancing: int  # rosters that advance from the pod
    picks: list[LivePick]  # in pick order; mine are those from your seat

    def __post_init__(self) -> None:
        object.__setattr__(self, "picks", sorted(self.picks, key=lambda pick: pick.overall))


class DraftStore(Protocol):
    def record_load(self, load: DraftLoad) -> None: ...

    def latest_ownership(self) -> OwnershipSnapshot | None: ...

    def draft_states(self) -> dict[str, str]:
        """Each loaded draft's state (Scheduled, Live, Completed...) as of its latest load."""
        ...

    def field_ownership(self) -> FieldOwnership: ...

    def contest_picks(self, contest_key: str) -> list[LivePick]:
        """Every pick made in a draft as of its last load, in pick order; none if it was
        never loaded."""
        ...

    def my_picks(self) -> dict[str, list[LivePick]]:
        """Your picks in each draft loaded here, in pick order."""
        ...

    def finished_picks(self) -> list[tuple[str, int]]:
        """Every pick in the finished drafts loaded here: player name and overall pick."""
        ...

    def log_suggestions(self, log: SuggestionLog) -> None: ...

    def suggestion_logs(self) -> list[SuggestionLog]:
        """Every logged request, oldest first."""
        ...

    def pod_win_snapshots(self) -> dict[str, PodWinSnapshot]: ...

    def save_pod_win_snapshot(self, contest_key: str, snapshot: PodWinSnapshot) -> None:
        """Keeps the first snapshot of a draft; later ones are ignored."""
        ...

    def save_underdog_board(self, board: UnderdogBoard) -> None:
        """Replaces any board saved for the draft; a later paste has every earlier pick."""
        ...

    def underdog_boards(self) -> dict[str, UnderdogBoard]: ...

    def save_round_pod(self, pod: RoundPod) -> None:
        """Replaces any pod saved for the draft and round."""
        ...

    def round_pods(self) -> dict[str, list[RoundPod]]:
        """Each draft's later pods, by round."""
        ...

    def save_adp_list(self, adp_list: AdpList) -> None:
        """Keeps the first list saved for a site and time; a repeat is ignored."""
        ...

    def adp_lists(self, source: str, since: datetime | None = None) -> list[AdpList]:
        """A site's saved ADP lists, oldest first."""
        ...


class MemoryDraftStore:
    """Keeps only the latest ownership snapshot; lost when the API restarts."""

    def __init__(self) -> None:
        self._latest: OwnershipSnapshot | None = None
        self._boards: dict[str, tuple[str, frozenset[str]]] = {}  # contest -> state, players
        self._picks: dict[str, list[LivePick]] = {}
        self._logs: list[SuggestionLog] = []
        self._snapshots: dict[str, PodWinSnapshot] = {}
        self._underdog: dict[str, UnderdogBoard] = {}
        self._round_pods: dict[tuple[str, int], RoundPod] = {}
        self._adp: dict[tuple[str, datetime], AdpList] = {}

    def record_load(self, load: DraftLoad) -> None:
        names = frozenset(pick.name for pick in load.draft.picks)
        self._boards[load.contest_key] = (load.draft.state, names)
        self._picks[load.contest_key] = sorted(load.draft.picks, key=lambda pick: pick.overall)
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

    def contest_picks(self, contest_key: str) -> list[LivePick]:
        return list(self._picks.get(contest_key, []))

    def my_picks(self) -> dict[str, list[LivePick]]:
        mine = {
            contest: [pick for pick in picks if pick.mine] for contest, picks in self._picks.items()
        }
        return {contest: picks for contest, picks in mine.items() if picks}

    def finished_picks(self) -> list[tuple[str, int]]:
        return [
            (pick.name, pick.overall)
            for contest, (state, _) in self._boards.items()
            if state == FINISHED
            for pick in self._picks[contest]
        ]

    def log_suggestions(self, log: SuggestionLog) -> None:
        self._logs.append(log)

    def suggestion_logs(self) -> list[SuggestionLog]:
        return list(self._logs)

    def pod_win_snapshots(self) -> dict[str, PodWinSnapshot]:
        return dict(self._snapshots)

    def save_pod_win_snapshot(self, contest_key: str, snapshot: PodWinSnapshot) -> None:
        self._snapshots.setdefault(contest_key, snapshot)

    def save_underdog_board(self, board: UnderdogBoard) -> None:
        self._underdog[board.draft_id] = board

    def underdog_boards(self) -> dict[str, UnderdogBoard]:
        return dict(self._underdog)

    def save_round_pod(self, pod: RoundPod) -> None:
        self._round_pods[pod.contest_key, pod.round] = pod

    def round_pods(self) -> dict[str, list[RoundPod]]:
        by_draft: dict[str, list[RoundPod]] = {}
        for _, pod in sorted(self._round_pods.items()):
            by_draft.setdefault(pod.contest_key, []).append(pod)
        return by_draft

    def save_adp_list(self, adp_list: AdpList) -> None:
        self._adp.setdefault((adp_list.source, adp_list.taken_at), adp_list)

    def adp_lists(self, source: str, since: datetime | None = None) -> list[AdpList]:
        found = [
            saved
            for saved in self._adp.values()
            if saved.source == source and (since is None or saved.taken_at >= since)
        ]
        return sorted(found, key=lambda saved: saved.taken_at)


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

    def contest_picks(self, contest_key: str) -> list[LivePick]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT overall, round, player, nfl_team, drafter, mine FROM picks"
                " WHERE contest_key = ? ORDER BY overall",
                (contest_key,),
            ).fetchall()
        return [
            LivePick(
                overall=overall,
                round=round_number,
                name=player,
                nfl_team=nfl_team,
                drafter=drafter,
                mine=bool(mine),
            )
            for overall, round_number, player, nfl_team, drafter, mine in rows
        ]

    def my_picks(self) -> dict[str, list[LivePick]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT contest_key, overall, round, player, nfl_team, drafter FROM picks"
                " WHERE mine = 1 ORDER BY contest_key, overall"
            ).fetchall()
        picks: dict[str, list[LivePick]] = {}
        for contest_key, overall, round_number, player, nfl_team, drafter in rows:
            picks.setdefault(contest_key, []).append(
                LivePick(
                    overall=overall,
                    round=round_number,
                    name=player,
                    nfl_team=nfl_team,
                    drafter=drafter,
                    mine=True,
                )
            )
        return picks

    def finished_picks(self) -> list[tuple[str, int]]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT player, overall FROM picks WHERE contest_key IN"
                " (SELECT contest_key FROM draft_loads"
                "  WHERE id IN (SELECT max(id) FROM draft_loads GROUP BY contest_key)"
                "  AND state = ?)"
                " ORDER BY contest_key, overall",
                (FINISHED,),
            ).fetchall()
        return [(player, overall) for player, overall in rows]

    def log_suggestions(self, log: SuggestionLog) -> None:
        """Saves the log; a failed write is logged and dropped, never failing the request."""
        try:
            with closing(self._connect()) as db, db:
                db.execute(
                    "INSERT INTO suggestion_log"
                    " (logged_at, platform, contest_key, roster_size, request, response)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        log.logged_at.isoformat(),
                        log.platform,
                        log.contest_key,
                        log.roster_size,
                        log.request,
                        log.response,
                    ),
                )
        except sqlite3.Error:
            logger.warning("could not save a suggestion log", exc_info=True)

    def suggestion_logs(self) -> list[SuggestionLog]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT logged_at, platform, contest_key, roster_size, request, response"
                " FROM suggestion_log ORDER BY id"
            ).fetchall()
        return [
            SuggestionLog(
                logged_at=datetime.fromisoformat(logged_at),
                platform=platform,
                contest_key=contest_key,
                roster_size=roster_size,
                request=request,
                response=response,
            )
            for logged_at, platform, contest_key, roster_size, request, response in rows
        ]

    def pod_win_snapshots(self) -> dict[str, PodWinSnapshot]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT contest_key, taken_at, pod_win FROM pod_win_snapshots"
            ).fetchall()
        return {
            contest_key: PodWinSnapshot(taken_at=datetime.fromisoformat(taken_at), pod_win=pod_win)
            for contest_key, taken_at, pod_win in rows
        }

    def save_pod_win_snapshot(self, contest_key: str, snapshot: PodWinSnapshot) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO pod_win_snapshots (contest_key, taken_at, pod_win)"
                " VALUES (?, ?, ?)",
                (contest_key, snapshot.taken_at.isoformat(), snapshot.pod_win),
            )

    def save_underdog_board(self, board: UnderdogBoard) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM underdog_board_picks WHERE draft_id = ?", (board.draft_id,))
            db.execute(
                "INSERT INTO underdog_boards (draft_id, saved_at, teams, seat, advancing)"
                " VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (draft_id) DO UPDATE SET saved_at = excluded.saved_at,"
                " teams = excluded.teams, seat = excluded.seat, advancing = excluded.advancing",
                (
                    board.draft_id,
                    board.saved_at.isoformat(),
                    board.teams,
                    board.seat,
                    board.advancing,
                ),
            )
            db.executemany(
                "INSERT INTO underdog_board_picks (draft_id, overall, round, player, nfl_team)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (board.draft_id, pick.overall, pick.round, pick.name, pick.nfl_team)
                    for pick in board.picks
                ],
            )

    def underdog_boards(self) -> dict[str, UnderdogBoard]:
        with closing(self._connect()) as db:
            boards = db.execute(
                "SELECT draft_id, saved_at, teams, seat, advancing FROM underdog_boards"
            ).fetchall()
            rows = db.execute(
                "SELECT draft_id, overall, round, player, nfl_team FROM underdog_board_picks"
                " ORDER BY draft_id, overall"
            ).fetchall()
        picks: dict[str, list[tuple[int, int, str, str]]] = {}
        for draft_id, overall, round_number, player, nfl_team in rows:
            picks.setdefault(draft_id, []).append((overall, round_number, player, nfl_team))
        return {
            draft_id: UnderdogBoard(
                draft_id=draft_id,
                saved_at=datetime.fromisoformat(saved_at),
                teams=teams,
                seat=seat,
                advancing=advancing,
                picks=[
                    LivePick(
                        overall=overall,
                        round=round_number,
                        name=player,
                        nfl_team=nfl_team,
                        drafter="",
                        mine=snake_slot(overall, teams) == seat,
                    )
                    for overall, round_number, player, nfl_team in picks.get(draft_id, [])
                ],
            )
            for draft_id, saved_at, teams, seat, advancing in boards
        }

    def save_round_pod(self, pod: RoundPod) -> None:
        saved = (pod.contest_key, pod.round)
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM round_pod_players WHERE contest_key = ? AND round = ?", saved)
            db.execute(
                "INSERT INTO round_pods (contest_key, round, saved_at, advancing)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT (contest_key, round) DO UPDATE SET"
                " saved_at = excluded.saved_at, advancing = excluded.advancing",
                (*saved, pod.saved_at.isoformat(), pod.advancing),
            )
            db.executemany(
                "INSERT INTO round_pod_players (contest_key, round, roster, place, player)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (*saved, number, place, player)
                    for number, roster in enumerate(pod.rosters, start=1)
                    for place, player in enumerate(roster, start=1)
                ],
            )

    def round_pods(self) -> dict[str, list[RoundPod]]:
        with closing(self._connect()) as db:
            pods = db.execute(
                "SELECT contest_key, round, saved_at, advancing FROM round_pods"
                " ORDER BY contest_key, round"
            ).fetchall()
            players = db.execute(
                "SELECT contest_key, round, roster, player FROM round_pod_players"
                " ORDER BY contest_key, round, roster, place"
            ).fetchall()
        rosters: dict[tuple[str, int], dict[int, list[str]]] = {}
        for contest_key, round_number, roster, player in players:
            pod = rosters.setdefault((contest_key, round_number), {})
            pod.setdefault(roster, []).append(player)
        by_draft: dict[str, list[RoundPod]] = {}
        for contest_key, round_number, saved_at, advancing in pods:
            by_draft.setdefault(contest_key, []).append(
                RoundPod(
                    contest_key=contest_key,
                    round=round_number,
                    saved_at=datetime.fromisoformat(saved_at),
                    advancing=advancing,
                    rosters=list(rosters.get((contest_key, round_number), {}).values()),
                )
            )
        return by_draft

    def save_adp_list(self, adp_list: AdpList) -> None:
        with closing(self._connect()) as db, db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO adp_lists (source, taken_at, complete) VALUES (?, ?, ?)",
                (
                    adp_list.source,
                    adp_list.taken_at.astimezone(UTC).isoformat(),
                    adp_list.complete,
                ),
            )
            if cursor.rowcount == 0:
                return
            db.executemany(
                "INSERT INTO adp_prices (list_id, player_key, player, position, nfl_team, adp)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (cursor.lastrowid, key, price.name, price.position, price.nfl_team, price.adp)
                    for key, price in adp_list.prices.items()
                ],
            )

    def adp_lists(self, source: str, since: datetime | None = None) -> list[AdpList]:
        start = since.astimezone(UTC).isoformat() if since else ""
        with closing(self._connect()) as db:
            lists = db.execute(
                "SELECT id, taken_at, complete FROM adp_lists"
                " WHERE source = ? AND taken_at >= ? ORDER BY taken_at",
                (source, start),
            ).fetchall()
            rows = db.execute(
                "SELECT list_id, player_key, player, position, nfl_team, adp FROM adp_prices"
                " WHERE list_id IN"
                " (SELECT id FROM adp_lists WHERE source = ? AND taken_at >= ?)",
                (source, start),
            ).fetchall()
        prices: dict[int, dict[str, AdpPrice]] = {}
        for list_id, key, player, position, nfl_team, adp in rows:
            prices.setdefault(list_id, {})[key] = AdpPrice(player, position, nfl_team, adp)
        return [
            AdpList(
                source=source,
                taken_at=datetime.fromisoformat(taken_at),
                prices=prices.get(list_id, {}),
                complete=bool(complete),
            )
            for list_id, taken_at, complete in lists
        ]

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path)
        db.execute("PRAGMA foreign_keys = ON")
        return db


def draft_store(settings: Settings) -> DraftStore:
    """A SQLite store at DRAFT_DB, or an in-memory one when it isn't set."""
    if settings.draft_db is None:
        return MemoryDraftStore()
    return SqliteDraftStore(settings.draft_db)
