"""Monte Carlo playoff lineups: what each candidate would add to the roster being drafted.

Each run is one playoff from seeding.playoff_runs: which teams play in the Wild Card,
Divisional, Conference and Super Bowl rounds. Each week a player whose team plays scores a
gamma-distributed number of points around his per-game mean (coefficient of variation
POINTS_CV), times a factor his whole team shares that week (TEAM_SD), so teammates have good
and bad weeks together. The best-ball lineup takes the best scorers that fit its slots, and a
player counts in a week when he's in it.

Per-game means come from ADP: within a position, the earlier the ADP the higher the mean,
along a curve from the position's top score down to its floor. It's a rough stand-in until
there are real projections, and since ADP already leans toward likely playoff teams it
counts team strength a little twice.

Every candidate is scored against the same runs and the same point draws (common random
numbers), so the gap between two candidates comes from the players rather than luck in
their own draws. The draws are seeded from the roster, so the same roster ranks the same.
"""

import asyncio
import math
import random
import zlib
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import numpy.typing as npt

from fantasy_api.best_ball.combos import AFC, NFC, RECEIVER, lineup
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.odds import Forecast, apply_adjustments
from fantasy_api.best_ball.seeding import PlayoffRun, playoff_runs
from fantasy_api.cache import Cached
from fantasy_api.sources.google_sheet import PlayerInfo

RUNS = 2_000
ROUNDS = 4
POINTS_CV = 0.5
TEAM_SD = 0.2
_SEED = 41


@dataclass(frozen=True)
class PointsCurve:
    top: float  # per-game points for the position's earliest ADP
    floor: float  # and for players far down it, or with no ADP
    decay: float  # position ranks for the gap above the floor to shrink by a factor of e


POINTS_CURVES: Mapping[str, PointsCurve] = {
    "QB": PointsCurve(top=24, floor=10, decay=12),
    "RB": PointsCurve(top=21, floor=5, decay=18),
    "WR": PointsCurve(top=21, floor=5, decay=24),
    "TE": PointsCurve(top=15, floor=4, decay=8),
    RECEIVER: PointsCurve(top=21, floor=4, decay=28),
}


@dataclass(frozen=True)
class PlayerSim:
    points: float  # expected best-ball points he'd add over the playoffs
    counted: float  # share of the playoff weeks he'd be in the lineup
    games: float  # expected playoff games for his team


@dataclass(frozen=True)
class PlayoffSamples:
    teams: tuple[str, ...]
    plays: npt.NDArray[np.bool_]  # (runs, ROUNDS, teams): whether the team plays that round

    @property
    def runs(self) -> int:
        return int(self.plays.shape[0])


def playoff_samples(runs: Sequence[PlayoffRun]) -> PlayoffSamples:
    teams = tuple(sorted(AFC | NFC))
    index = {team: i for i, team in enumerate(teams)}
    plays = np.zeros((len(runs), ROUNDS, len(teams)), dtype=bool)
    for run, result in enumerate(runs):
        for week, playing in enumerate(result.rounds):
            plays[run, week, [index[team] for team in playing]] = True
    return PlayoffSamples(teams, plays)


def sample_forecast(forecast: Forecast, runs: int = RUNS) -> PlayoffSamples:
    """Playoff runs from the forecast's schedule, ratings and adjustments."""
    games, ratings = apply_adjustments(forecast.games, forecast.ratings, forecast.adjustments)
    every_team = {team: 0.0 for team in AFC | NFC} | ratings
    return playoff_samples(playoff_runs(games, runs, random.Random(_SEED), every_team))


class PlayoffSamplesCache:
    """Playoff runs kept for the forecast they came from.

    The runs don't depend on the roster, and the same forecast comes back on every
    suggestion while drafting, so the last few are kept.
    """

    def __init__(self, *, size: int = 8, runs: int = RUNS) -> None:
        self._size = size
        self._runs = runs
        self._samples: dict[tuple[datetime, tuple[tuple[str, float], ...]], PlayoffSamples] = {}

    async def get(self, forecast: Cached[Forecast]) -> PlayoffSamples:
        key = (forecast.fetched_at, tuple(sorted(forecast.value.adjustments.items())))
        if key not in self._samples:
            samples = await asyncio.to_thread(sample_forecast, forecast.value, self._runs)
            if len(self._samples) >= self._size:
                del self._samples[next(iter(self._samples))]
            self._samples[key] = samples
        return self._samples[key]


def points_per_game(players: Iterable[PlayerInfo]) -> dict[PlayerInfo, float]:
    """Each player's mean points per game, from his ADP rank within his position."""
    by_position: defaultdict[str, list[PlayerInfo]] = defaultdict(list)
    for info in players:
        if info.position in POINTS_CURVES:
            by_position[info.position].append(info)
    means: dict[PlayerInfo, float] = {}
    for position, infos in by_position.items():
        curve = POINTS_CURVES[position]
        ranked = sorted(infos, key=lambda info: (info.adp is None, info.adp or 0.0, info.name))
        for rank, info in enumerate(ranked):
            above_floor = 0.0 if info.adp is None else math.exp(-rank / curve.decay)
            means[info] = curve.floor + (curve.top - curve.floor) * above_floor
    return means


def roster_seed(roster: Iterable[PlayerInfo]) -> int:
    return zlib.crc32("|".join(sorted(info.name for info in roster)).encode())


def simulate_picks(
    platform: Platform,
    roster: Sequence[PlayerInfo],
    candidates: Sequence[PlayerInfo],
    means: Mapping[PlayerInfo, float],
    samples: PlayoffSamples,
    seed: int,
) -> list[PlayerSim]:
    """What each candidate would add to the roster's best-ball lineups, in candidate order."""
    players = [*roster, *candidates]
    team_index = {team: i for i, team in enumerate(samples.teams)}
    columns = [team_index.get(info.nfl_team, -1) for info in players]
    on_a_team = np.array([column >= 0 for column in columns])
    plays = samples.plays[:, :, columns] & on_a_team

    rng = np.random.default_rng(seed)
    shape = 1 / POINTS_CV**2
    mean = np.array([means.get(info, 0.0) for info in players])
    draws = rng.gamma(shape, mean / shape, size=plays.shape)
    team_factor = rng.lognormal(
        -(TEAM_SD**2) / 2, TEAM_SD, size=(*plays.shape[:2], len(team_index))
    )
    points = np.where(plays, draws * team_factor[:, :, columns], 0.0)

    slots = sorted(lineup(platform), key=len)
    positions = [info.position for info in players]
    base = len(roster)
    roster_points = _best_ball(points[:, :, :base], positions[:base], slots)[0].sum(axis=1)

    results = []
    for offset in range(len(candidates)):
        column = base + offset
        chosen = [*range(base), column]
        totals, used = _best_ball(points[:, :, chosen], [positions[i] for i in chosen], slots)
        counted = used[:, :, -1] & plays[:, :, column]
        results.append(
            PlayerSim(
                points=float((totals.sum(axis=1) - roster_points).mean()),
                counted=float(counted.mean()),
                games=float(plays[:, :, column].sum(axis=1).mean()),
            )
        )
    return results


def _best_ball(
    points: npt.NDArray[np.float64],
    positions: Sequence[str],
    slots: Sequence[frozenset[str]],
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.bool_]]:
    """Each week's lineup score, and which players it used, filling slots narrowest first.

    Each slot takes the best open player it can. That's the best lineup when any two slots
    either take the same positions, one takes all of the other's, or no player fits both,
    which holds for both platforms since DraftKings lists WR and TE and Underdog lists W/T.
    """
    used = np.zeros(points.shape, dtype=bool)
    totals = np.zeros(points.shape[:2])
    for slot in slots:
        eligible = np.array([position in slot for position in positions], dtype=bool)
        open_points = np.where(eligible & ~used, points, -np.inf)
        if open_points.shape[-1] == 0:
            continue
        best = open_points.argmax(axis=-1)[..., None]
        value = np.take_along_axis(open_points, best, axis=-1)
        filled = np.isfinite(value)
        totals += np.where(filled, value, 0.0)[..., 0]
        np.put_along_axis(used, best, np.take_along_axis(used, best, axis=-1) | filled, axis=-1)
    return totals, used
