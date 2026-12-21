"""The other rosters in your pod, the ones to beat in Wild Card week.

A DraftKings playoff contest drafts in pods of POD_SIZE, in snake order. Only Wild Card week
scores the pod, and its top roster advances; later rounds are against other pods' winners.
Underdog's pods can be other sizes and can advance more than one roster.

Each opponent's picks so far come from the last load of a DraftKings draft or a pasted
Underdog board, and each pick's slot from its overall number. The rest of their picks, in
snake order, go to the earliest ADP still on the board that keeps them within the position
limits, which is about how the field drafts.
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from fantasy_api.best_ball.models import LivePick, Platform
from fantasy_api.best_ball.suggestions import PositionLimit, capped_reason, limit_position
from fantasy_api.sources.google_sheet import PlayerInfo

POD_SIZE = 6


@dataclass(frozen=True)
class Opponent:
    roster: tuple[PlayerInfo, ...]  # picks made so far that the sheet knows
    picks: tuple[int, ...]  # overall numbers still to come


def snake_pick(round_number: int, slot: int, size: int = POD_SIZE) -> int:
    """The overall number of a slot's pick in a round."""
    start = (round_number - 1) * size
    return start + (slot if round_number % 2 else size - slot + 1)


def snake_slot(overall: int, size: int = POD_SIZE) -> int:
    """The draft slot, 1 to size, that makes an overall pick."""
    round_number = (overall - 1) // size + 1
    position = (overall - 1) % size + 1
    return position if round_number % 2 else size - position + 1


def pod_opponents(
    picks: Sequence[LivePick],
    find: Callable[[str], PlayerInfo | None],
    current_pick: int,
    rounds: int,
    size: int = POD_SIZE,
) -> list[Opponent]:
    """Every other slot's roster so far and picks to come; yours is the slot of your own
    picks, or of the current pick before you've made one."""
    mine = next((pick.overall for pick in picks if pick.mine), current_pick)
    my_slot = snake_slot(mine, size)
    made = {pick.overall for pick in picks}
    rosters: dict[int, list[PlayerInfo]] = {
        slot: [] for slot in range(1, size + 1) if slot != my_slot
    }
    for pick in sorted(picks, key=lambda pick: pick.overall):
        slot = snake_slot(pick.overall, size)
        info = find(pick.name)
        if slot in rosters and not pick.mine and info is not None:
            rosters[slot].append(info)
    return [
        Opponent(
            roster=tuple(roster),
            picks=tuple(
                overall
                for round_number in range(1, rounds + 1)
                if (overall := snake_pick(round_number, slot, size)) not in made
            ),
        )
        for slot, roster in rosters.items()
    ]


def fill_pod(
    platform: Platform,
    opponents: Sequence[Opponent],
    pool: Sequence[PlayerInfo],
    limits: Mapping[str, PositionLimit],
    rounds: int,
) -> list[list[PlayerInfo]]:
    """Each opponent's finished roster: their picks to come, in order, each taking the
    earliest ADP left in the pool that their position limits allow."""
    board = sorted((info for info in pool if info.adp), key=lambda info: (info.adp, info.name))
    rosters = [list(opponent.roster) for opponent in opponents]
    counts = [
        Counter(limit_position(platform, info.position) for info in roster) for roster in rosters
    ]
    turns = sorted((pick, n) for n, opponent in enumerate(opponents) for pick in opponent.picks)
    gone: set[PlayerInfo] = set()
    for _, n in turns:
        left = rounds - len(rosters[n])
        if left <= 0:
            continue
        for info in board:
            position = limit_position(platform, info.position)
            if info in gone or capped_reason(position, counts[n], limits, left) is not None:
                continue
            gone.add(info)
            rosters[n].append(info)
            counts[n][position] += 1
            break
    return rosters
