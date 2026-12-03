import pytest

from fantasy_api.best_ball.models import LivePick, Platform
from fantasy_api.best_ball.pod import (
    Opponent,
    fill_pod,
    pod_opponents,
    snake_pick,
    snake_slot,
)
from fantasy_api.best_ball.suggestions import PositionLimit
from fantasy_api.sources.google_sheet import PlayerInfo


def player(name: str, position: str = "WR", adp: float | None = None) -> PlayerInfo:
    return PlayerInfo(name=name, position=position, nfl_team="KC", adp=adp)


def pick(overall: int, name: str, *, mine: bool = False) -> LivePick:
    return LivePick(
        overall=overall,
        round=(overall - 1) // 6 + 1,
        name=name,
        nfl_team="KC",
        drafter="fixture-me" if mine else f"user{overall:02}",
        mine=mine,
    )


@pytest.mark.parametrize(
    ("round_number", "slot", "overall"), [(1, 1, 1), (1, 6, 6), (2, 6, 7), (2, 1, 12), (3, 4, 16)]
)
def test_the_snake_reverses_every_other_round(round_number: int, slot: int, overall: int) -> None:
    assert snake_pick(round_number, slot) == overall
    assert snake_slot(overall) == slot


BOARD = {name: player(name) for name in ["A", "B", "C", "Me", "D"]}


def test_opponents_are_every_other_slot_with_their_picks_so_far_and_to_come() -> None:
    picks = [pick(1, "A"), pick(2, "B"), pick(3, "C"), pick(4, "Me", mine=True), pick(5, "D")]

    opponents = pod_opponents(picks, BOARD.get, current_pick=6, rounds=2)

    assert opponents == [
        Opponent(roster=(BOARD["A"],), picks=(12,)),
        Opponent(roster=(BOARD["B"],), picks=(11,)),
        Opponent(roster=(BOARD["C"],), picks=(10,)),
        Opponent(roster=(BOARD["D"],), picks=(8,)),
        Opponent(roster=(), picks=(6, 7)),
    ]


def test_before_your_first_pick_your_slot_is_the_current_picks() -> None:
    opponents = pod_opponents([pick(1, "A"), pick(2, "B")], BOARD.get, current_pick=3, rounds=1)

    assert [opponent.roster for opponent in opponents] == [
        (BOARD["A"],),
        (BOARD["B"],),
        (),
        (),
        (),
    ]
    assert [opponent.picks for opponent in opponents] == [(), (), (4,), (5,), (6,)]


def test_picks_the_sheet_doesnt_know_are_left_off_the_roster() -> None:
    [first, *_] = pod_opponents([pick(1, "Unknown")], BOARD.get, current_pick=2, rounds=1)

    assert first == Opponent(roster=(), picks=())


def test_opponents_take_the_earliest_adp_left_in_pick_order() -> None:
    early, middle, late = player("Early", adp=5), player("Middle", adp=10), player("Late", adp=20)
    unranked = player("Unranked")
    opponents = [Opponent(roster=(), picks=(9,)), Opponent(roster=(), picks=(8,))]

    rosters = fill_pod(Platform.DRAFTKINGS, opponents, [late, unranked, middle, early], {}, 12)

    assert rosters == [[middle], [early]]


def test_opponents_keep_to_the_position_limits() -> None:
    quarterback = player("QB One", "QB", adp=1)
    another = player("QB Two", "QB", adp=2)
    receiver = player("WR", "WR", adp=30)
    opponent = Opponent(roster=(quarterback,), picks=(7,))
    limits = {"QB": PositionLimit(min=0, max=1)}

    [roster] = fill_pod(Platform.DRAFTKINGS, [opponent], [another, receiver], limits, 12)

    assert roster == [quarterback, receiver]


def test_a_full_roster_picks_no_more() -> None:
    full = Opponent(roster=tuple(player(f"P{i}", adp=i) for i in range(2)), picks=(7,))

    [roster] = fill_pod(Platform.DRAFTKINGS, [full], [player("Spare", adp=50)], {}, rounds=2)

    assert len(roster) == 2
