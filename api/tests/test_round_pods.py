import pytest

from fantasy_api import normalize
from fantasy_api.best_ball.round_pods import read_rosters
from fantasy_api.sources.google_sheet import PlayerInfo

PLAYERS = {
    normalize.player_name(name): PlayerInfo(name=name, position=position, nfl_team=team)
    for name, position, team in [
        ("Josh Allen", "QB", "BUF"),
        ("James Cook III", "RB", "BUF"),
        ("Patrick Mahomes", "QB", "KC"),
        ("Travis Kelce", "W/T", "KC"),
        ("A.J. Brown", "W/T", "NE"),
        ("Jalen Hurts", "QB", "PHI"),
    ]
}


def read(text: str, size: int = 2) -> list[list[str]]:
    rosters = read_rosters(text, PLAYERS, normalize.player_name, size).rosters
    return [[info.name for info in roster] for roster in rosters]


def test_reads_names_whatever_surrounds_them() -> None:
    text = """user01\t61.4 pts
Josh Allen\tQB - BUF\t24.1
James Cook\tRB - BUF\t12.0

user02
1  Patrick Mahomes
Patrick Mahomes
QB
Travis Kelce
"""

    assert read(text) == [["Josh Allen", "James Cook III"], ["Patrick Mahomes", "Travis Kelce"]]


def test_reads_shortened_names_by_their_position_and_team() -> None:
    text = "J. Allen\n12\nQB - BUF\nJ. Allen\n2.06\nA. Brown\nW/T - NE\nA.J. Brown"

    assert read(text) == [["Josh Allen", "A.J. Brown"]]


def test_the_same_player_can_be_on_two_rosters() -> None:
    text = "Josh Allen\nTravis Kelce\nJosh Allen\nA.J. Brown"

    assert read(text) == [["Josh Allen", "Travis Kelce"], ["Josh Allen", "A.J. Brown"]]


def test_refuses_a_paste_that_does_not_split_and_names_what_it_missed() -> None:
    with pytest.raises(ValueError, match=r"Found 3 players.*Not matched to a player: Rookie Name"):
        read("Josh Allen\nRookie Name\nPatrick Mahomes\nTravis Kelce")


def test_refuses_a_roster_with_the_same_player_twice() -> None:
    with pytest.raises(ValueError, match="Roster 1 came out with the same player twice"):
        read("Josh Allen\nTravis Kelce\nJosh Allen\nA.J. Brown", size=4)


def test_refuses_text_without_players() -> None:
    with pytest.raises(ValueError, match="Found 0 players"):
        read("nothing here")
