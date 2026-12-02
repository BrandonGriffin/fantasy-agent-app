import pytest

from fantasy_api.best_ball.availability import (
    DEFAULT_SPREAD,
    MIN_PICKS,
    AdpSpread,
    availability,
    fit_spread,
)


def test_a_player_is_there_half_the_time_at_his_adp() -> None:
    assert availability(30.5, 1, 31) == pytest.approx(0.5, abs=0.01)


def test_the_odds_fall_as_the_later_pick_moves_past_his_adp() -> None:
    odds = [availability(30.0, 1, later) for later in (20, 30, 40, 50)]

    assert odds == sorted(odds, reverse=True)
    assert odds[0] > 0.9 > 0.1 > odds[-1]


def test_a_player_who_has_slid_past_his_adp_is_likely_taken_soon() -> None:
    slid = availability(20.0, 30, 34)
    not_due = availability(40.0, 30, 34)

    assert slid < 0.5 < not_due


def test_players_without_an_adp_or_a_later_pick_already_passed_are_there() -> None:
    assert availability(None, 1, 30) == 1.0
    assert availability(0.0, 1, 30) == 1.0
    assert availability(10.0, 30, 30) == 1.0


def test_a_wider_spread_makes_a_reach_less_certain() -> None:
    tight = AdpSpread(base=1.0, per_pick=0.0, picks=0)
    wide = AdpSpread(base=10.0, per_pick=0.0, picks=0)

    assert availability(40.0, 1, 30, tight) > availability(40.0, 1, 30, wide) > 0.5


def test_too_few_picks_keep_the_default_spread() -> None:
    assert fit_spread([(10.0, 12)] * (MIN_PICKS - 1)) == DEFAULT_SPREAD


def test_the_spread_is_fit_to_how_far_picks_land_from_adp() -> None:
    picks = [
        (adp, round(adp + gap))
        for adp in (10.0, 20.0, 40.0, 60.0)
        for gap in (-0.1 * adp, 0.1 * adp, -0.2 * adp, 0.2 * adp) * 20
    ]

    spread = fit_spread(picks)

    assert spread.picks == len(picks)
    assert spread.per_pick == pytest.approx(0.15 * 1.2533, abs=0.02)
    assert spread.sd(60.0) > spread.sd(10.0)


def test_the_fit_never_goes_below_a_minimum_spread() -> None:
    spread = fit_spread([(10.0, 10), (20.0, 20)] * MIN_PICKS)

    assert spread.per_pick == 0.0
    assert spread.base == 0.5
