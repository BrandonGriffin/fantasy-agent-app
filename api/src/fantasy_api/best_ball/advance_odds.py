"""Monte Carlo odds of finishing in a league's advancing spots, ported from the old app.

Each team's remaining weeks are drawn from its weekly scoring, shrunk toward the season-wide
average so a team with a few weeks of data isn't judged on one big week. A sum of k independent
normal weeks is itself normal with k times the mean and variance, so each run draws one final
total per team instead of one per week.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

PRIOR_WEEKS = 4
SIMULATIONS = 10_000


@dataclass(frozen=True)
class WeeklyStats:
    weeks: int
    mean: float
    variance: float  # population variance of the weekly points


@dataclass(frozen=True)
class TeamInput:
    username: str
    total: float
    mean: float
    variance: float


def weekly_stats(points: Sequence[float]) -> WeeklyStats | None:
    if not points:
        return None
    mean = sum(points) / len(points)
    variance = max(sum(p * p for p in points) / len(points) - mean * mean, 0.0)
    return WeeklyStats(weeks=len(points), mean=mean, variance=variance)


def shrink(team_value: float, team_weeks: int, prior_value: float) -> float:
    return (team_weeks * team_value + PRIOR_WEEKS * prior_value) / (team_weeks + PRIOR_WEEKS)


def sample_variance(population_variance: float, weeks: int) -> float:
    variance = max(population_variance, 0.0)
    return variance * weeks / (weeks - 1) if weeks > 1 else variance


def team_inputs(
    totals: Mapping[str, float], stats: Mapping[str, WeeklyStats], prior: WeeklyStats
) -> list[TeamInput]:
    teams = []
    for username, total in totals.items():
        own = stats.get(username)
        if own is None:
            teams.append(TeamInput(username, total, prior.mean, prior.variance))
            continue
        teams.append(
            TeamInput(
                username,
                total,
                mean=shrink(own.mean, own.weeks, prior.mean),
                variance=shrink(
                    sample_variance(own.variance, own.weeks), own.weeks, prior.variance
                ),
            )
        )
    return teams


def simulate(
    teams: Sequence[TeamInput],
    weeks_remaining: int,
    advancing_spots: int,
    *,
    runs: int = SIMULATIONS,
    seed: int | None = None,
) -> dict[str, float]:
    """Each team's share of runs that finish in the top `advancing_spots`."""
    if not teams:
        return {}
    totals = np.array([team.total for team in teams])
    if weeks_remaining <= 0:
        finals = totals[np.newaxis, :]
        runs = 1
    else:
        rng = np.random.default_rng(seed)
        means = np.array([team.mean for team in teams]) * weeks_remaining
        spreads = np.array([math.sqrt(team.variance * weeks_remaining) for team in teams])
        finals = totals + means + spreads * rng.standard_normal((runs, len(teams)))
    spots = min(advancing_spots, len(teams))
    top = np.argsort(-finals, axis=1, kind="stable")[:, :spots]
    counts = np.bincount(top.ravel(), minlength=len(teams))
    return {team.username: float(counts[index]) / runs for index, team in enumerate(teams)}
