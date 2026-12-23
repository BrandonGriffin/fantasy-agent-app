import pytest

from fantasy_api.best_ball.lineup_sim import playoff_samples
from fantasy_api.best_ball.second_bye import SecondBye, second_bye_discount, second_byes
from fantasy_api.best_ball.seeding import PlayoffRun


def run(wild_card: set[str], divisional: set[str]) -> PlayoffRun:
    return PlayoffRun(rounds=(frozenset(wild_card), frozenset(divisional)))


SAMPLES = playoff_samples(
    [
        run({"KC", "DEN", "PHI"}, {"BUF", "SF", "KC", "PHI"}),
        run({"KC", "DEN", "PHI"}, {"BUF", "SF", "KC", "PHI"}),
        run({"KC", "BUF", "PHI"}, {"DEN", "SF", "KC", "PHI"}),
        run({"KC", "DEN", "SF"}, {"BUF", "PHI", "KC", "SF"}),
    ]
)


def test_odds_that_both_teams_have_the_bye() -> None:
    found = second_byes(SAMPLES, ["SF", "KC"], [])

    assert found == {"BUF": SecondBye("SF", 0.5), "DEN": SecondBye("SF", 0.25)}


def test_any_of_the_rosters_teams_counts_and_the_likeliest_is_named() -> None:
    assert second_byes(SAMPLES, ["PHI", "SF"], [])["BUF"] == SecondBye("SF", 0.75)


def test_two_marked_teams_are_sure_to_share_it() -> None:
    assert second_byes(None, ["SF"], ["BUF", "SF"]) == {"BUF": SecondBye("SF", 1.0)}
    assert second_byes(SAMPLES, ["SF"], ["BUF", "SF"])["BUF"] == SecondBye("SF", 1.0)


def test_nothing_to_share_without_a_roster() -> None:
    assert second_byes(SAMPLES, [], ["BUF", "SF"]) == {}


def test_the_discount_grows_with_the_odds() -> None:
    assert second_bye_discount(None, 0.25) == 1.0
    assert second_bye_discount(SecondBye("SF", 0.6), 0.25) == pytest.approx(0.55)
    assert second_bye_discount(SecondBye("SF", 1.0), 0.25) == 0.25
