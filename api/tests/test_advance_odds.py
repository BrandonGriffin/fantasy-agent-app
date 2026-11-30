import pytest

from fantasy_api.best_ball.advance_odds import (
    PRIOR_WEEKS,
    TeamInput,
    WeeklyStats,
    sample_variance,
    shrink,
    simulate,
    team_inputs,
    weekly_stats,
)


def test_weekly_stats_are_the_mean_and_population_variance() -> None:
    stats = weekly_stats([100.0, 120.0, 140.0])

    assert stats is not None
    assert (stats.weeks, stats.mean) == (3, 120.0)
    assert stats.variance == pytest.approx(800 / 3)
    assert weekly_stats([]) is None


def test_shrink_weighs_a_teams_weeks_against_four_prior_weeks() -> None:
    assert PRIOR_WEEKS == 4
    assert shrink(160.0, 4, 120.0) == 140.0
    assert shrink(160.0, 0, 120.0) == 120.0


def test_sample_variance_corrects_for_few_weeks() -> None:
    assert sample_variance(100.0, 4) == pytest.approx(400 / 3)
    assert sample_variance(100.0, 1) == 100.0
    assert sample_variance(-1e-9, 3) == 0.0


def test_teams_without_weeks_get_the_season_prior() -> None:
    prior = WeeklyStats(weeks=100, mean=120.0, variance=900.0)
    stats = {"a": WeeklyStats(weeks=4, mean=160.0, variance=300.0)}

    a, b = team_inputs({"a": 1000.0, "b": 900.0}, stats, prior)

    assert (a.username, a.total, a.mean) == ("a", 1000.0, 140.0)
    assert a.variance == pytest.approx((4 * 400 + 4 * 900) / 8)
    assert b == TeamInput("b", 900.0, mean=120.0, variance=900.0)


def test_with_no_weeks_left_the_current_top_teams_advance() -> None:
    teams = [
        TeamInput(name, total, 120.0, 900.0) for name, total in [("a", 10), ("b", 30), ("c", 20)]
    ]

    assert simulate(teams, 0, 2) == {"a": 0.0, "b": 1.0, "c": 1.0}


def test_a_big_lead_with_few_weeks_left_almost_always_advances() -> None:
    teams = [
        TeamInput("leader", 1500.0, 120.0, 900.0),
        TeamInput("second", 1300.0, 120.0, 900.0),
        TeamInput("far", 1000.0, 120.0, 900.0),
    ]

    odds = simulate(teams, 2, 1, runs=5000, seed=1)

    assert odds["leader"] > 0.99
    assert odds["far"] == 0.0
    assert sum(odds.values()) == pytest.approx(1.0)


def test_close_teams_split_the_spot_and_a_seed_repeats() -> None:
    teams = [TeamInput("a", 1000.0, 120.0, 900.0), TeamInput("b", 1000.0, 120.0, 900.0)]

    odds = simulate(teams, 3, 1, runs=20000, seed=7)

    assert odds["a"] == pytest.approx(0.5, abs=0.02)
    assert simulate(teams, 3, 1, runs=20000, seed=7) == odds
