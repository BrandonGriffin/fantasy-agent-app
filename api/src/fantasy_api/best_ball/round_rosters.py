"""My playoff-round rosters and how my player shares compare with the rest of my pods.

DraftKings' entry endpoint returns only my own roster, but every player on it carries
percentDrafted: the share of the teams in that contest that have him, me included. So in a
12-team pod 25% means three teams, me and two opponents; in a 6-team pod 16.67% means me alone.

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
from typing import Any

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


@dataclass
class RoundSyncResult:
    entries: int = 0
    already_stored: int = 0
    fetched: int = 0
    failures: list[str] = field(default_factory=list)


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
    slots = asyncio.Semaphore(max_concurrent)
    cookie_rejected = asyncio.Event()

    async def fetch_one(entry: RoundEntry) -> None:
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
                result.failures.append(f"contest {entry.contest_id}: {err}")
                return
            league_store.save_round_roster(
                path,
                entry.contest_id,
                entry.entry_key,
                entry.round_number,
                entry.entrants,
                [(player.name, player.percent_drafted) for player in roster.players],
            )
            result.fetched += 1

    try:
        async with asyncio.TaskGroup() as tasks:
            for entry in missing:
                tasks.create_task(fetch_one(entry))
    except* draftkings.DraftKingsAuthError as rejected:
        raise rejected.exceptions[0] from None
    return result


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
