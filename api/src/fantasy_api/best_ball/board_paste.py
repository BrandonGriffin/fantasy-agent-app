"""Underdog's draft board, as text the user copied from the draft page and pasted in.

Each pick made copies as five lines: the player's first initial and last name, the overall
pick number, "position - team", the name again and round.pick. The board copies team by
team, so picks are put in order by their numbers, and anything else on the page (column
headers, empty cells, the clock) doesn't fit that shape and is left out.

A name is matched to the ADP tab by its first initial, last name and team, then by position
when that leaves more than one, then by the one with an ADP. One still shared, or not on the
tab, is reported unmatched instead of guessed.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from fantasy_api import normalize
from fantasy_api.sources.google_sheet import PlayerInfo

_PICK = re.compile(
    r"^(?P<name>[^\n]+?)[ \t]*\n+(?P<overall>\d+)[ \t]*\n+"
    r"(?P<position>QB|RB|W/T) - (?P<team>[A-Z]{2,3})[ \t]*\n+"
    r"(?P=name)[ \t]*\n+(?P<round>\d+)\.(?P<slot>\d+)[ \t]*$",
    re.MULTILINE,
)
_ON_THE_CLOCK = re.compile(r"On the clock\s*\n+\s*[\d:]+\s*\n+\s*(\d+)\.(\d+)")


@dataclass(frozen=True)
class BoardPick:
    overall: int
    round: int
    shown: str  # as the board shows it, e.g. "A. St. Brown"
    position: str
    nfl_team: str
    player: PlayerInfo | None  # the ADP tab's row; None when unmatched


@dataclass(frozen=True)
class Board:
    picks: list[BoardPick]  # by overall number
    teams: int | None  # None when only round 1's picks say nothing about it
    on_the_clock: int | None  # the overall number of the pick being made, when shown


def parse_board(text: str, players: Iterable[PlayerInfo]) -> Board:
    """The picks on the pasted board, matched to the ADP tab's players."""
    found: dict[int, re.Match[str]] = {}
    for match in _PICK.finditer(text.replace("\r\n", "\n")):
        found.setdefault(int(match["overall"]), match)
    teams = next(
        (
            (overall - int(match["slot"])) // (int(match["round"]) - 1)
            for overall, match in sorted(found.items())
            if int(match["round"]) > 1
        ),
        None,
    )
    names = BoardNames(players)
    picks = [
        BoardPick(
            overall=overall,
            round=int(match["round"]),
            shown=match["name"],
            position=match["position"],
            nfl_team=normalize.nfl_team(match["team"]),
            player=names.find(match["name"], match["position"], match["team"]),
        )
        for overall, match in sorted(found.items())
    ]
    clock = _ON_THE_CLOCK.search(text)
    on_the_clock = (
        (int(clock[1]) - 1) * teams + int(clock[2]) if clock and teams is not None else None
    )
    return Board(picks=picks, teams=teams, on_the_clock=on_the_clock)


class BoardNames:
    """Finds players by the shortened names Underdog shows."""

    def __init__(self, players: Iterable[PlayerInfo]) -> None:
        self._index = _index(players)

    def find(self, shown: str, position: str, team: str) -> PlayerInfo | None:
        return _find(self._index, shown, position, team)


def short_name(name: str) -> tuple[str, str]:
    """(first initial, rest of the name), normalized: how Underdog's board shortens it."""
    first, _, rest = name.strip().partition(" ")
    return first[:1].lower(), normalize.player_name(rest)


def _index(players: Iterable[PlayerInfo]) -> dict[tuple[str, str, str], list[PlayerInfo]]:
    index: dict[tuple[str, str, str], list[PlayerInfo]] = defaultdict(list)
    for info in players:
        if info.nfl_team:
            index[(*short_name(info.name), normalize.nfl_team(info.nfl_team))].append(info)
    return index


def _find(
    index: dict[tuple[str, str, str], list[PlayerInfo]], shown: str, position: str, team: str
) -> PlayerInfo | None:
    found = index.get((*short_name(shown), normalize.nfl_team(team)), [])
    if len(found) > 1:
        found = [info for info in found if info.position == position] or found
    if len(found) > 1:
        found = [info for info in found if info.adp] or found
    return found[0] if len(found) == 1 else None


_DRAFT_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def draft_id(link: str) -> str | None:
    """The draft ID in an Underdog draft link, or a bare ID; None if there's none."""
    found = _DRAFT_ID.search(link)
    return found.group().lower() if found else None
