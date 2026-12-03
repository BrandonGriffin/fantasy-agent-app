import pytest

from fantasy_api.best_ball.exposure import (
    SuperBowlExposure,
    exposure,
    live_rosters,
    overlap_discount,
    overlaps,
)

BUF_STACK = ["BUF", "BUF", "BUF", "SEA", "KC"]
SF_MIX = ["SF", "SF", "BUF", "KC"]


def test_a_roster_is_live_with_three_players_in_the_super_bowl() -> None:
    assert live_rosters([BUF_STACK, SF_MIX], ("BUF", "DET")) == 1
    assert live_rosters([BUF_STACK, SF_MIX], ("KC", "SF")) == 1
    assert live_rosters([BUF_STACK, SF_MIX], ("KC", "DET")) == 0
    assert live_rosters([BUF_STACK, SF_MIX], ("BUF", "SF")) == 2


def test_a_teams_overlap_is_weighted_by_the_odds_of_each_super_bowl_it_reaches() -> None:
    super_bowls = {("BUF", "SF"): 0.3, ("BUF", "PHI"): 0.1, ("KC", "PHI"): 0.6}

    result = overlaps([BUF_STACK, SF_MIX], super_bowls)

    assert result["BUF"] == pytest.approx((0.3 * 1.0 + 0.1 * 0.5) / 0.4)
    assert result["SF"] == pytest.approx(1.0)
    assert result["PHI"] == pytest.approx(0.1 * 0.5 / 0.7)
    assert result["KC"] == 0.0


def test_teams_that_never_reach_the_super_bowl_have_no_overlap() -> None:
    assert "DET" not in overlaps([SF_MIX], {("BUF", "DET"): 0.0, ("KC", "SF"): 1.0})


def test_without_other_rosters_nothing_overlaps() -> None:
    assert overlaps([], {("BUF", "SF"): 1.0}) == {}


def test_exposure_lists_the_likeliest_super_bowls_first() -> None:
    super_bowls = {("BUF", "SF"): 0.3, ("KC", "PHI"): 0.6, ("BUF", "DET"): 0.1, ("KC", "SF"): 0}

    assert exposure([BUF_STACK, SF_MIX], super_bowls, limit=3) == [
        SuperBowlExposure("KC", "PHI", 0.6, 0),
        SuperBowlExposure("BUF", "SF", 0.3, 2),
        SuperBowlExposure("BUF", "DET", 0.1, 1),
    ]


@pytest.mark.parametrize(
    ("overlap", "factor", "discount"),
    [(None, 0.5, 1.0), (0.0, 0.5, 1.0), (1.0, 0.5, 0.5), (0.4, 0.5, 0.8), (1.0, 1.0, 1.0)],
)
def test_the_discount_reaches_the_factor_when_every_roster_overlaps(
    overlap: float | None, factor: float, discount: float
) -> None:
    assert overlap_discount(overlap, factor) == pytest.approx(discount)
