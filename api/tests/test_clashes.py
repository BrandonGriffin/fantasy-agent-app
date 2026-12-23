import pytest

from fantasy_api.best_ball.clashes import Clash, clash_discount, clashes
from fantasy_api.best_ball.lineup_sim import playoff_samples
from fantasy_api.best_ball.seeding import PlayoffGame, PlayoffRun


def run(*rounds: list[tuple[str, str]]) -> PlayoffRun:
    games = tuple(tuple(PlayoffGame(home, away) for home, away in games) for games in rounds)
    return PlayoffRun(
        rounds=tuple(frozenset(team for game in week for team in game) for week in rounds),
        games=games,
    )


SAMPLES = playoff_samples(
    [
        run([("BUF", "KC"), ("DEN", "LAC")], [("NE", "KC")]),
        run([("BUF", "KC"), ("DEN", "LAC")], [("NE", "BUF")]),
        run([("BUF", "LAC"), ("DEN", "KC")], [("NE", "KC")]),
        run([("BUF", "LAC"), ("DEN", "HOU")], [("NE", "LAC")]),
    ]
)


def test_clashes_count_the_first_two_rounds_against_the_rosters_teams() -> None:
    met = clashes(SAMPLES, ["BUF", "DEN", "NE", "NE"])

    assert met["KC"] == (Clash("BUF", 0.5, 0.0), Clash("DEN", 0.25, 0.0), Clash("NE", 0.0, 0.5))
    assert met["BUF"] == (Clash("NE", 0.0, 0.25),)
    assert "PHI" not in met


def test_no_clashes_without_a_roster_or_for_a_free_agent() -> None:
    assert clashes(SAMPLES, []) == {}
    assert clashes(SAMPLES, ["FA"]) == {}


def test_the_discount_grows_with_the_odds_of_a_wild_card_meeting() -> None:
    assert clash_discount([], 0.25) == 1.0
    assert clash_discount([Clash("BUF", 0.4, 0.9)], 0.25) == pytest.approx(0.7)
    assert clash_discount([Clash("BUF", 0.6, 0.0), Clash("DEN", 0.4, 0.0)], 0.25) == 0.25
