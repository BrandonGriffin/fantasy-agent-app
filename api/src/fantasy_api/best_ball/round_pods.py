"""Your pods in the playoff rounds after the Wild Card round, read from rosters you paste.

The sites build a new pod for every roster that advances, and neither lays one out the way it
does a draft. So the reader looks for players rather than a layout: it takes every player it
knows in the order he appears and starts a new roster each time one is full. Your own roster is
already known, so finding it whole in the paste shows the split landed in the right places.

A player who can't be matched would shift every roster after him. The count then usually stops
being a multiple of the roster size and the paste is refused, and names that weren't matched are
always reported.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from fantasy_api.best_ball.board_paste import BoardNames
from fantasy_api.sources.google_sheet import PlayerInfo

_SHORT_NAME = re.compile(r"^[A-Z]\. \S")
_POSITION_AND_TEAM = re.compile(r"^(QB|RB|WR|TE|W/T) - ([A-Z]{2,3})$")
_LOOKS_LIKE_A_NAME = re.compile(r"^[A-Z][\w.'\u2019-]*(?: [A-Z][\w.'\u2019-]*){1,3}$")
_CELLS_TO_TEAM = 3


@dataclass(frozen=True)
class RoundPod:
    contest_key: str  # the draft the roster came from
    round: int  # 2 for the Divisional round to 4 for the Super Bowl
    saved_at: datetime
    advancing: int
    rosters: list[list[str]]  # player names, your roster first


@dataclass(frozen=True)
class PastedRosters:
    rosters: list[list[PlayerInfo]]
    unmatched: list[str]  # text that looks like a player's name but isn't one on the sheet


def read_rosters(
    text: str, players: Mapping[str, PlayerInfo], key: Callable[[str], str], size: int
) -> PastedRosters:
    """The rosters in the paste, in order. Raises ValueError if they don't come out whole."""
    names = BoardNames(players.values())
    cells = [cell.strip() for cell in re.split(r"[\n\t]", text) if cell.strip()]
    found: list[PlayerInfo] = []
    unmatched: list[str] = []
    for i, cell in enumerate(cells):
        info = players.get(key(cell)) or _short(cells, i, names)
        if info is None:
            if _LOOKS_LIKE_A_NAME.match(cell) and cell not in unmatched:
                unmatched.append(cell)
        elif not found or info != found[-1]:
            found.append(info)
    if not found or len(found) % size:
        raise ValueError(
            f"Found {len(found)} players, but rosters here have {size} each, so the count should"
            f" be a multiple of {size}.{_not_matched(unmatched)}"
        )
    rosters = [found[start : start + size] for start in range(0, len(found), size)]
    for number, roster in enumerate(rosters, start=1):
        if len(set(roster)) < size:
            raise ValueError(
                f"Roster {number} came out with the same player twice, so a player before him is"
                f" missing or extra.{_not_matched(unmatched)}"
            )
    return PastedRosters(rosters, unmatched)


def _short(cells: list[str], i: int, names: BoardNames) -> PlayerInfo | None:
    """The player for a name like "J. Allen", from the position and team just after it."""
    if not _SHORT_NAME.match(cells[i]):
        return None
    for cell in cells[i + 1 : i + 1 + _CELLS_TO_TEAM]:
        if _SHORT_NAME.match(cell):
            return None
        if found := _POSITION_AND_TEAM.match(cell):
            return names.find(cells[i], found[1], found[2])
    return None


def _not_matched(unmatched: list[str]) -> str:
    if not unmatched:
        return ""
    return f" Not matched to a player: {', '.join(unmatched[:10])}."
