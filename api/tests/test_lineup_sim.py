import math
from datetime import UTC, datetime

import pytest

from fantasy_api.best_ball.lineup_sim import (
    POINTS_CURVES,
    PlayoffSamplesCache,
    playoff_samples,
    points_per_game,
    roster_seed,
    simulate_picks,
)
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.odds import Forecast
from fantasy_api.best_ball.seeding import PlayoffRun, SeasonOdds
from fantasy_api.cache import Cached
from fantasy_api.sources.google_sheet import PlayerInfo

FOUR_ROUNDS = ("KC", "KC", "KC", "KC")


def run(*rounds: str | tuple[str, ...]) -> PlayoffRun:
    """A playoff where each round's teams are given; missing rounds have nobody playing."""
    teams = [frozenset((r,) if isinstance(r, str) else r) for r in rounds]
    return PlayoffRun(tuple(teams + [frozenset()] * (4 - len(teams))))


def player(name: str, position: str, team: str = "KC", adp: float | None = None) -> PlayerInfo:
    return PlayerInfo(name=name, position=position, nfl_team=team, adp=adp)


def test_points_per_game_fall_with_adp_rank_within_a_position() -> None:
    first = player("First QB", "QB", adp=3)
    second = player("Second QB", "QB", adp=40)
    undrafted = player("No ADP QB", "QB")
    back = player("Only RB", "RB", adp=50)
    kicker = player("Kicker", "K", adp=1)

    means = points_per_game([second, undrafted, kicker, first, back])

    qb = POINTS_CURVES["QB"]
    assert means[first] == qb.top
    assert means[second] == pytest.approx(qb.floor + (qb.top - qb.floor) * math.exp(-1 / 12))
    assert means[undrafted] == qb.floor
    assert means[back] == POINTS_CURVES["RB"].top
    assert kicker not in means


def test_a_candidate_whose_team_never_plays_adds_nothing() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)])
    out = player("Out QB", "QB", team="DAL")

    [result] = simulate_picks(Platform.DRAFTKINGS, [], [out], {out: 20.0}, samples, seed=1)

    assert (result.points, result.counted, result.games) == (0.0, 0.0, 0.0)


def test_a_candidate_for_an_open_slot_counts_every_week_his_team_plays() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS), run("KC")])
    quarterback = player("KC QB", "QB")

    [result] = simulate_picks(
        Platform.DRAFTKINGS, [], [quarterback], {quarterback: 20.0}, samples, seed=1
    )

    assert result.games == 2.5
    assert result.counted == 5 / 8
    assert result.points > 0


def test_a_backup_behind_better_players_rarely_counts() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 200)
    roster = [
        player("QB", "QB"),
        player("RB", "RB"),
        player("WR1", "WR"),
        player("WR2", "WR"),
        player("TE1", "TE"),
        player("TE2", "TE"),
    ]
    third_te = player("TE3", "TE")
    second_rb = player("RB2", "RB")
    means = {info: 20.0 for info in roster} | {third_te: 4.0, second_rb: 20.0}

    backup, starter = simulate_picks(
        Platform.DRAFTKINGS, roster, [third_te, second_rb], means, samples, seed=1
    )

    assert backup.counted < 0.1
    assert starter.counted > 0.3
    assert starter.points > 5 * backup.points


def test_an_underdog_receiver_fills_a_receiver_slot() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)])
    receiver = player("W/T", "W/T")

    [result] = simulate_picks(Platform.UNDERDOG, [], [receiver], {receiver: 15.0}, samples, seed=1)

    assert result.counted == 1.0


def test_the_same_roster_gives_the_same_results() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS), run("KC", "KC")] * 50)
    roster = [player("QB", "QB")]
    candidates = [player("RB", "RB"), player("WR", "WR")]
    means = {info: 15.0 for info in [*roster, *candidates]}
    seed = roster_seed(roster)

    first = simulate_picks(Platform.DRAFTKINGS, roster, candidates, means, samples, seed)
    again = simulate_picks(Platform.DRAFTKINGS, roster, candidates, means, samples, seed)

    assert first == again


def test_the_roster_seed_ignores_pick_order() -> None:
    one, two = player("A", "QB"), player("B", "RB")

    assert roster_seed([one, two]) == roster_seed([two, one])


def forecast(adjustments: dict[str, float]) -> Cached[Forecast]:
    odds = SeasonOdds(runs=0, teams={}, super_bowls={})
    value = Forecast(season=2026, games=[], ratings={}, odds=odds, adjustments=adjustments)
    return Cached(value, datetime(2026, 12, 1, tzinfo=UTC))


@pytest.mark.anyio
async def test_samples_are_kept_for_each_forecast_and_adjustments() -> None:
    cache = PlayoffSamplesCache(runs=20)

    first = await cache.get(forecast({}))
    again = await cache.get(forecast({}))
    adjusted = await cache.get(forecast({"KC": -3.0}))

    assert again is first
    assert adjusted is not first
    assert first.runs == 20
    assert first.plays.shape == (20, 4, 32)
    assert (first.plays.sum(axis=2) == [12, 8, 4, 2]).all()
