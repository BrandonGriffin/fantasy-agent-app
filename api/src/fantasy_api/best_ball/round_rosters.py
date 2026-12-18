"""My playoff-round rosters, my opponents' rosters, and how my player shares compare with the
rest of my pods.

DraftKings' entry endpoint returns one entry's roster, mine or an opponent's, and every player
on it carries percentDrafted: the share of the teams in that contest that have him, me
included. So in a 12-team pod 25% means three teams, me and two opponents; in a 6-team pod
16.67% means me alone.

A player's field share is estimated from the pods where I have him: opponents with him over
opponents in those pods. Pods are formed without regard to my roster, so those opponents are a
fair sample of the round, but a player on one of my teams rests on 11 opponents (5 in a 6-team
pod) and players I don't have can't be measured at all.
"""

import asyncio
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

from fantasy_api.best_ball import league_store
from fantasy_api.best_ball.league_store import RoundRosterRow
from fantasy_api.sources import draftkings

Log = Callable[[str], None]


@dataclass(frozen=True)
class RoundEntry:
    contest_id: int
    entry_key: str
    draft_group_id: int
    round_number: int
    entrants: int


@dataclass(frozen=True)
class OpponentEntry:
    contest_id: int
    entry_key: str
    draft_group_id: int
    round_number: int
    user_name: str


class _Entry(Protocol):
    @property
    def contest_id(self) -> int: ...

    @property
    def entry_key(self) -> str: ...

    @property
    def draft_group_id(self) -> int: ...


@dataclass
class RoundSyncResult:
    entries: int = 0
    already_stored: int = 0
    fetched: int = 0
    failures: list[str] = field(default_factory=list)
    pods_without_standings: int = 0


@dataclass(frozen=True)
class PlayerOwnership:
    name: str
    my_teams: int
    my_share: float
    field_teams: int  # opponents with him, in the pods where I have him
    field_slots: int  # opponents in those pods
    field_share: float

    @property
    def edge(self) -> float:
        return self.my_share - self.field_share


def round_entries(
    contests: Sequence[Mapping[str, Any]], round_by_draft_group: Mapping[int, int]
) -> list[RoundEntry]:
    """My entry in each live contest from a playoff round's draft groups, each contest once."""
    entries: dict[int, RoundEntry] = {}
    for contest in contests:
        round_number = round_by_draft_group.get(contest.get("DraftGroupId", -1))
        if round_number is None:
            continue
        contest_id = int(contest["ContestId"])
        entries[contest_id] = RoundEntry(
            contest_id=contest_id,
            entry_key=str(contest["UserContestId"]),
            draft_group_id=int(contest["DraftGroupId"]),
            round_number=round_number,
            entrants=int(contest["NumberOfEntrants"]),
        )
    return list(entries.values())


async def sync_round_rosters(
    path: Path,
    client: httpx.AsyncClient,
    round_by_draft_group: Mapping[int, int],
    *,
    max_concurrent: int = 4,
    log: Log = print,
) -> RoundSyncResult:
    """Fetch the roster of every round entry not stored yet; rosters never change once drafted.

    The live contests list is read but not saved over the stored one, which the round-one
    dashboard still reads.
    """
    league_store.create_schema(path)
    result = RoundSyncResult()
    html = await draftkings.fetch_live_contests(client)
    entries = round_entries(draftkings.parse_live_contest_list(html), round_by_draft_group)
    stored = league_store.stored_round_entry_keys(path)
    missing = [entry for entry in entries if entry.entry_key not in stored]
    result.entries = len(entries)
    result.already_stored = len(entries) - len(missing)
    log(f"{len(entries)} round entries, {len(missing)} to fetch")

    def save(entry: RoundEntry, players: list[tuple[str, float]]) -> None:
        league_store.save_round_roster(
            path, entry.contest_id, entry.entry_key, entry.round_number, entry.entrants, players
        )

    await _fetch_rosters(
        client,
        missing,
        save,
        lambda entry: f"contest {entry.contest_id}",
        result,
        max_concurrent,
    )
    return result


def opponent_entries(
    pods: Sequence[league_store.RoundPod], round_number: int, username: str
) -> list[OpponentEntry]:
    """Every other team's entry in the stored pod leaderboards, each entry once."""
    entries: dict[str, OpponentEntry] = {}
    for pod in pods:
        if pod.draft_group_id is None:
            continue
        for standing in pod.standings:
            if standing.username == username or standing.entry_key is None:
                continue
            entries[standing.entry_key] = OpponentEntry(
                contest_id=pod.contest_id,
                entry_key=standing.entry_key,
                draft_group_id=pod.draft_group_id,
                round_number=round_number,
                user_name=standing.username,
            )
    return list(entries.values())


async def sync_opponent_rosters(
    path: Path,
    client: httpx.AsyncClient,
    round_by_draft_group: Mapping[int, int],
    username: str,
    *,
    max_concurrent: int = 4,
    log: Log = print,
) -> RoundSyncResult:
    """Fetch the roster of every opponent in my round pods not stored yet.

    Opponents' entry keys come from the pod leaderboards the league sync stored, so this makes
    no request except the rosters themselves; a pod with no stored leaderboard is skipped.
    """
    league_store.create_schema(path)
    result = RoundSyncResult()
    entries: list[OpponentEntry] = []
    for round_number in sorted(set(round_by_draft_group.values())):
        groups = [group for group, number in round_by_draft_group.items() if number == round_number]
        pods = league_store.load_round(path, groups)
        result.pods_without_standings += sum(1 for pod in pods if not pod.standings)
        entries.extend(opponent_entries(pods, round_number, username))
    stored = league_store.stored_opponent_entry_keys(path)
    missing = [entry for entry in entries if entry.entry_key not in stored]
    result.entries = len(entries)
    result.already_stored = len(entries) - len(missing)
    log(
        f"{len(entries)} opponent entries, {len(missing)} to fetch;"
        f" {result.pods_without_standings} pods have no stored leaderboard"
    )

    def save(entry: OpponentEntry, players: list[tuple[str, float]]) -> None:
        league_store.save_opponent_roster(
            path, entry.contest_id, entry.entry_key, entry.round_number, entry.user_name, players
        )

    await _fetch_rosters(
        client,
        missing,
        save,
        lambda entry: f"contest {entry.contest_id} entry {entry.entry_key}",
        result,
        max_concurrent,
    )
    return result


async def _fetch_rosters[E: _Entry](
    client: httpx.AsyncClient,
    entries: Sequence[E],
    save: Callable[[E, list[tuple[str, float]]], None],
    describe: Callable[[E], str],
    result: RoundSyncResult,
    max_concurrent: int,
) -> None:
    """Fetch and save each entry's roster a few at a time; a rejected cookie stops them all."""
    slots = asyncio.Semaphore(max_concurrent)
    cookie_rejected = asyncio.Event()

    async def fetch_one(entry: E) -> None:
        async with slots:
            if cookie_rejected.is_set():
                return
            try:
                text = await draftkings.fetch_entry_roster(
                    client, entry.draft_group_id, entry.entry_key
                )
                roster = draftkings.parse_entry_roster(text)
            except draftkings.DraftKingsAuthError:
                cookie_rejected.set()
                raise
            except draftkings.DraftKingsError as err:
                result.failures.append(f"{describe(entry)}: {err}")
                return
            save(entry, [(player.name, player.percent_drafted) for player in roster.players])
            result.fetched += 1

    try:
        async with asyncio.TaskGroup() as tasks:
            for entry in entries:
                tasks.create_task(fetch_one(entry))
    except* draftkings.DraftKingsAuthError as rejected:
        raise rejected.exceptions[0] from None


def ownership(rows: Sequence[RoundRosterRow]) -> list[PlayerOwnership]:
    """Each of my players' share of my teams against the opponents' share, biggest edge first."""
    my_entries = len({row.contest_id for row in rows})
    mine: dict[str, int] = defaultdict(int)
    field_teams: dict[str, int] = defaultdict(int)
    field_slots: dict[str, int] = defaultdict(int)
    for row in rows:
        teams_with_him = round(row.percent_drafted * row.entrants / 100)
        mine[row.player_name] += 1
        field_teams[row.player_name] += max(teams_with_him - 1, 0)
        field_slots[row.player_name] += row.entrants - 1
    players = [
        PlayerOwnership(
            name=name,
            my_teams=count,
            my_share=count / my_entries,
            field_teams=field_teams[name],
            field_slots=field_slots[name],
            field_share=field_teams[name] / field_slots[name] if field_slots[name] else 0.0,
        )
        for name, count in mine.items()
    ]
    return sorted(players, key=lambda player: (-player.edge, player.name))
