"""Monte Carlo playoff lineups: what each candidate would add to the roster being drafted.

Each run is one playoff from seeding.playoff_runs: who plays whom, and where, in the Wild
Card, Divisional, Conference and Super Bowl rounds. Each week a player whose team plays
scores a gamma-distributed number of points with his per-game mean and spread, times three
factors:

- the matchup: his team's expected points in that game over its expected points against an
  average team on a neutral field, from the odds page's ratings. A game's projected margin
  is the rating gap plus HOME_FIELD, and a team's expected points are half of LEAGUE_TOTAL
  plus half its margin. His mean already reflects his own team's strength, so only the
  opponent and the venue move it. Capped at MATCHUP_MIN to MATCHUP_MAX.
- a factor his whole team shares that week (TEAM_SD), so teammates have good and bad weeks
  together;
- a factor both teams in the game share (GAME_SD), for shootouts and slogs, which is what
  makes a player from the other side of a stack's game worth something.

The team and game factors are lognormal with a mean of 1 and split TOTAL_SD between them,
so adding the game factor doesn't change how much a player's weeks swing. The best-ball
lineup takes the best scorers that fit its slots, and a player counts in a week when he's
in it.

The starting guess for a player's mean comes from ADP: within a position, the earlier the
ADP the higher the mean, along a curve from the position's top score down to its floor, with
a spread of POINTS_CV times the mean. An ADP of 0, Underdog's for an undrafted player,
counts as none. ADP already leans toward likely playoff teams, so on
its own it counts team strength a little twice. With this season's games (player_stats), the
mean and variance are each a blend of his season's and the guess's, the guess counting as
PRIOR_GAMES games and his season as its recency-weighted games, so a player with a full,
recent season is mostly his own numbers and one with a game or two, or none lately, stays
near the guess. A player counted out of the playoffs (with_injury) scores nothing.

With your later picks filled in (future_picks), each candidate is scored on the finished
roster he'd lead to, against the roster finished without him, so what he adds includes how
he changes the rest of the draft. Without them, he's scored on the roster as it is.

Each candidate also gets his tail points: how much he raises the average of the roster's
best TAIL_SHARE of playoff totals, the runs that win tournaments. A player whose big weeks
land when the roster's do adds more there than on average; a steady one adds about the same.

With the other rosters in your pod (pod), each candidate also gets his pod chance: the
share of runs in which his finished roster's Wild Card week lineup is among the pod's
advancing top scorers in the same run, ties split. With one advancing, as in DraftKings'
pods, that's the chance to win the pod. Players on bye teams score nothing that week.

Once a playoff round is under way, simulate_round scores a pod instead: every player keeps his
points so far, and only the share of his game still to play is drawn.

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
from dataclasses import dataclass, replace
from datetime import datetime

import numpy as np
import numpy.typing as npt

from fantasy_api.best_ball.combos import AFC, NFC, RECEIVER, lineup
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.odds import Forecast, adjusted_bracket, apply_adjustments
from fantasy_api.best_ball.player_stats import OUT_FOR_PLAYOFFS, PlayerForm, RecentForm
from fantasy_api.best_ball.playoff_scores import PlayerRound
from fantasy_api.best_ball.seeding import (
    HOME_FIELD,
    LiveGame,
    PlayoffGame,
    PlayoffRun,
    playoff_runs,
)
from fantasy_api.cache import Cached
from fantasy_api.sources.google_sheet import PlayerInfo

RUNS = 2_000
ROUNDS = 4
POINTS_CV = 0.5
PRIOR_GAMES = 3
TOTAL_SD = 0.2
GAME_SD = 0.1
TEAM_SD = math.sqrt(TOTAL_SD**2 - GAME_SD**2)
LEAGUE_TOTAL = 44.0
MATCHUP_MIN = 0.75
MATCHUP_MAX = 1.25
TAIL_SHARE = 0.1
MATCHUP_SHOWN = 0.1  # share of his team's games an opponent needs to be named
_SEED = 41
_MIN_VARIANCE = 1e-6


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
class PlayerPoints:
    mean: float  # points per game
    sd: float
    season_games: int = 0  # this season's games behind the numbers; 0 for ADP alone
    injury_status: str | None = None
    recent: RecentForm | None = None
    ruled_out: bool = False  # counted out of the playoffs for his injury


@dataclass(frozen=True)
class Matchup:
    opponent: str
    factor: float  # his points against them over his points against an average team
    share: float  # share of his team's simulated playoff games against them


@dataclass(frozen=True)
class FuturePick:
    pick: int  # overall number
    name: str
    position: str


@dataclass(frozen=True)
class PlayerSim:
    points: float  # expected best-ball points he'd add over the playoffs
    counted: float  # share of the playoff weeks he'd be in the lineup
    games: float  # expected playoff games for his team
    per_game: float  # the points per game simulated
    season_games: int  # this season's games behind it; 0 for ADP alone
    injury_status: str | None
    best_matchup: Matchup | None = None  # his easiest likely opponent
    worst_matchup: Matchup | None = None  # and toughest, when it's a different team
    recent: RecentForm | None = None  # his last few games; None for ADP alone
    ruled_out: bool = False  # counted out of the playoffs for his injury
    future: tuple[FuturePick, ...] = ()  # the later picks simulated with him
    pod_win: float | None = None  # chance his roster advances from the pod in Wild Card week
    pod_shares: tuple[float, ...] = ()  # each other pod roster's chance to, in pod order
    tail_points: float = 0.0  # what he adds to the roster's best TAIL_SHARE of playoff totals


type Fill = Sequence[tuple[FuturePick, PlayerInfo]]
type _Weeks = npt.NDArray[np.float64]
type Pod = Sequence[Sequence[PlayerInfo]]  # the other rosters in the pod


@dataclass(frozen=True)
class PlayoffSamples:
    teams: tuple[str, ...]
    plays: npt.NDArray[np.bool_]  # (runs, ROUNDS, teams): whether the team plays that round
    opponent: npt.NDArray[np.int8]  # (runs, ROUNDS, teams): index of the team it plays, or -1
    matchup: npt.NDArray[np.float64]  # (runs, ROUNDS, teams): matchup factor; 1 when off

    @property
    def runs(self) -> int:
        return int(self.plays.shape[0])


def playoff_samples(
    runs: Sequence[PlayoffRun], ratings: Mapping[str, float] | None = None
) -> PlayoffSamples:
    """The runs as arrays; without ratings every matchup factor is 1."""
    teams = tuple(sorted(AFC | NFC))
    index = {team: i for i, team in enumerate(teams)}
    shape = (len(runs), ROUNDS, len(teams))
    plays = np.zeros(shape, dtype=bool)
    opponent = np.full(shape, -1, dtype=np.int8)
    matchup = np.ones(shape)
    for run, result in enumerate(runs):
        for week, playing in enumerate(result.rounds):
            plays[run, week, [index[team] for team in playing]] = True
        for week, games in enumerate(result.games):
            for game in games:
                home, away = index[game.home], index[game.away]
                opponent[run, week, home], opponent[run, week, away] = away, home
                if ratings is not None:
                    home_field = 0.0 if game.neutral else HOME_FIELD
                    margin = ratings[game.home] - ratings[game.away] + home_field
                    matchup[run, week, home] = matchup_factor(ratings[game.home], margin)
                    matchup[run, week, away] = matchup_factor(ratings[game.away], -margin)
    return PlayoffSamples(teams, plays, opponent, matchup)


def matchup_factor(rating: float, margin: float) -> float:
    """A team's expected points with this margin over its expected points against an
    average team on a neutral field."""
    half = LEAGUE_TOTAL / 2
    factor = (half + margin / 2) / (half + rating / 2)
    return min(MATCHUP_MAX, max(MATCHUP_MIN, factor))


def sample_forecast(forecast: Forecast, runs: int = RUNS) -> PlayoffSamples:
    """Playoff runs from the forecast's schedule, ratings and adjustments."""
    games, ratings = apply_adjustments(forecast.games, forecast.ratings, forecast.adjustments)
    bracket = adjusted_bracket(forecast.bracket, forecast.ratings, forecast.adjustments)
    every_team = {team: 0.0 for team in AFC | NFC} | ratings
    return playoff_samples(
        playoff_runs(games, runs, random.Random(_SEED), every_team, bracket), every_team
    )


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


def expected_games(samples: PlayoffSamples) -> dict[str, float]:
    """Each team's expected playoff games."""
    games = samples.plays.sum(axis=1).mean(axis=0)
    return {team: float(games[i]) for i, team in enumerate(samples.teams)}


def wild_card_players(samples: PlayoffSamples, roster: Iterable[PlayerInfo]) -> float:
    """How many of the roster's players are expected to play in the Wild Card round."""
    plays = samples.plays[:, 0, :].mean(axis=0)
    column = {team: i for i, team in enumerate(samples.teams)}
    return sum(float(plays[column[info.nfl_team]]) for info in roster if info.nfl_team in column)


def adp_points(players: Iterable[PlayerInfo]) -> dict[PlayerInfo, PlayerPoints]:
    """Each player's points per game guessed from his ADP rank within his position."""
    by_position: defaultdict[str, list[PlayerInfo]] = defaultdict(list)
    for info in players:
        if info.position in POINTS_CURVES:
            by_position[info.position].append(info)
    points: dict[PlayerInfo, PlayerPoints] = {}
    for position, infos in by_position.items():
        curve = POINTS_CURVES[position]
        ranked = sorted(infos, key=lambda info: (not _drafted(info), info.adp or 0.0, info.name))
        for rank, info in enumerate(ranked):
            above_floor = math.exp(-rank / curve.decay) if _drafted(info) else 0.0
            mean = curve.floor + (curve.top - curve.floor) * above_floor
            points[info] = PlayerPoints(mean=mean, sd=POINTS_CV * mean)
    return points


def with_form(guess: PlayerPoints, form: PlayerForm | None) -> PlayerPoints:
    """The guess blended with this season's games, the guess counting as PRIOR_GAMES and
    the season as its recency-weighted games."""
    if form is None or form.games == 0:
        return guess
    games = form.weight
    weight = PRIOR_GAMES + games
    mean = (games * form.mean + PRIOR_GAMES * guess.mean) / weight
    variance = (games * form.variance + PRIOR_GAMES * guess.sd**2) / weight
    return PlayerPoints(
        mean=max(mean, 0.0),
        sd=math.sqrt(variance),
        season_games=form.games,
        recent=form.recent,
    )


def with_injury(points: PlayerPoints, status: str | None, returning: bool) -> PlayerPoints:
    """The points with his injury status; zero if it rules him out and he isn't returning."""
    if status in OUT_FOR_PLAYOFFS and not returning:
        return replace(points, mean=0.0, sd=0.0, injury_status=status, ruled_out=True)
    return replace(points, injury_status=status)


_NO_POINTS = PlayerPoints(mean=0.0, sd=0.0)


def _drafted(info: PlayerInfo) -> bool:
    """Whether he has an ADP; Underdog's tab gives undrafted players 0."""
    return info.adp is not None and info.adp > 0


def roster_seed(roster: Iterable[PlayerInfo]) -> int:
    return zlib.crc32("|".join(sorted(info.name for info in roster)).encode())


def simulate_picks(
    platform: Platform,
    roster: Sequence[PlayerInfo],
    candidates: Sequence[PlayerInfo],
    per_game: Mapping[PlayerInfo, PlayerPoints],
    samples: PlayoffSamples,
    seed: int,
    fills: Sequence[Fill] | None = None,
    base_fills: Sequence[Fill] | None = None,
    pods: Sequence[Pod] | None = None,
    advancing: int = 1,
) -> list[PlayerSim]:
    """What each candidate would add to the roster's best-ball lineups, in candidate order.

    With fills, each candidate's roster is finished with his fill and compared with the
    roster finished with his base fill, the later picks made without him. With pods, the
    other rosters each candidate's finished roster would face in Wild Card week, with
    `advancing` of the pod going through.
    """
    fills = fills if fills is not None else [()] * len(candidates)
    base_fills = base_fills if base_fills is not None else [()] * len(candidates)
    players = [*roster, *candidates]
    known = set(players)
    pod_players = (info for pod in pods or () for other in pod for info in other)
    fill_players = (info for fill in [*base_fills, *fills] for _, info in fill)
    for info in [*fill_players, *pod_players]:
        if info not in known:
            known.add(info)
            players.append(info)
    index = {info: i for i, info in enumerate(players)}
    team_index = {team: i for i, team in enumerate(samples.teams)}
    columns = [team_index.get(info.nfl_team, -1) for info in players]
    on_a_team = np.array([column >= 0 for column in columns])
    plays = samples.plays[:, :, columns] & on_a_team

    rng = np.random.default_rng(seed)
    expected = [per_game.get(info, _NO_POINTS) for info in players]
    mean = np.array([points.mean for points in expected])
    variance = np.maximum(np.array([points.sd**2 for points in expected]), _MIN_VARIANCE)
    scored = mean > 0
    shape = np.where(scored, mean**2 / variance, 1.0)
    scale = np.where(scored, variance / np.where(scored, mean, 1.0), 0.0)
    draws = rng.gamma(shape, scale, size=plays.shape)
    team_factor = rng.lognormal(-(TEAM_SD**2) / 2, TEAM_SD, size=samples.matchup.shape)
    factor = samples.matchup * team_factor * _game_factor(samples, rng)
    points = np.where(plays, draws * factor[:, :, columns], 0.0)

    slots = sorted(lineup(platform), key=len)
    positions = [info.position for info in players]
    base = len(roster)
    baselines: dict[tuple[int, ...], npt.NDArray[np.float64]] = {}

    def baseline_points(fill: Fill) -> npt.NDArray[np.float64]:
        without = (*range(base), *(index[info] for _, info in fill))
        if without not in baselines:
            totals = _best_ball(points[:, :, without], [positions[i] for i in without], slots)[0]
            baselines[without] = totals.sum(axis=1)
        return baselines[without]

    wild_card: dict[tuple[int, ...], npt.NDArray[np.float64]] = {}

    def wild_card_week(other: Sequence[PlayerInfo]) -> npt.NDArray[np.float64]:
        columns_in = tuple(index[info] for info in other)
        if columns_in not in wild_card:
            week = points[:, :1, columns_in]
            lineups = _best_ball(week, [positions[i] for i in columns_in], slots)[0]
            wild_card[columns_in] = lineups[:, 0]
        return wild_card[columns_in]

    results = []
    for offset, (fill, base_fill) in enumerate(zip(fills, base_fills, strict=True)):
        column = base + offset
        chosen = [*range(base), *(index[info] for _, info in fill), column]
        totals, used = _best_ball(points[:, :, chosen], [positions[i] for i in chosen], slots)
        playoff = totals.sum(axis=1)
        baseline = baseline_points(base_fill)
        counted = used[:, :, -1] & plays[:, :, column] & scored[column]
        shares: tuple[float, ...] = ()
        if pods is not None and pods[offset]:
            shares = _win_shares([totals[:, 0], *map(wild_card_week, pods[offset])], advancing)
        results.append(
            PlayerSim(
                points=float((playoff - baseline).mean()),
                counted=float(counted.mean()),
                games=float(plays[:, :, column].sum(axis=1).mean()),
                per_game=expected[column].mean,
                season_games=expected[column].season_games,
                injury_status=expected[column].injury_status,
                **_matchups(samples, columns[column]),
                recent=expected[column].recent,
                ruled_out=expected[column].ruled_out,
                future=tuple(future for future, _ in fill),
                pod_win=shares[0] if shares else None,
                pod_shares=shares[1:],
                tail_points=_tail_mean(playoff) - _tail_mean(baseline),
            )
        )
    return results


@dataclass(frozen=True)
class RosterRound:
    points: float  # its best lineup's points so far
    win: float  # chance to finish the round in the pod's advancing spots
    players_left: int  # with some of their game still to play


def simulate_round(
    platform: Platform,
    rosters: Sequence[Sequence[PlayerInfo]],
    per_game: Mapping[PlayerInfo, PlayerPoints],
    rounds: Mapping[PlayerInfo, PlayerRound],
    games: Sequence[LiveGame],
    ratings: Mapping[str, float],
    advancing: int,
    runs: int = RUNS,
) -> list[RosterRound]:
    """Where each roster in a pod stands in a round whose games are set, in pod order."""
    players = list(dict.fromkeys(info for roster in rosters for info in roster))
    index = {info: i for i, info in enumerate(players)}
    matchups = [PlayoffGame(g.game.home, g.game.away, g.game.neutral) for g in games]
    teams = frozenset(team for game in matchups for team in (game.home, game.away))
    every_team = {team: 0.0 for team in AFC | NFC} | dict(ratings)
    samples = playoff_samples([PlayoffRun((teams,), (tuple(matchups),))], every_team)
    column = {team: i for i, team in enumerate(samples.teams)}
    columns = [column.get(info.nfl_team, 0) for info in players]

    rng = np.random.default_rng(roster_seed(players))
    expected = [per_game.get(info, _NO_POINTS) for info in players]
    left = np.array([rounds[info].left for info in players])
    mean = np.array([points.mean for points in expected])
    variance = np.maximum(np.array([points.sd**2 for points in expected]), _MIN_VARIANCE)
    scoring = (mean > 0) & (left > 0)
    shape = np.where(scoring, left * mean**2 / variance, 0.0)
    scale = np.where(scoring, variance / np.where(mean > 0, mean, 1.0), 0.0)
    week = replace(
        samples,
        opponent=np.repeat(samples.opponent[:, :1], runs, axis=0),
        matchup=np.repeat(samples.matchup[:, :1], runs, axis=0),
    )
    team_factor = rng.lognormal(-(TEAM_SD**2) / 2, TEAM_SD, size=week.matchup.shape)
    factor = (week.matchup * team_factor * _game_factor(week, rng))[:, 0, columns]
    scored = np.array([rounds[info].points for info in players])
    final = scored + rng.gamma(shape, scale, size=(runs, len(players))) * factor

    slots = sorted(lineup(platform), key=len)

    def lineups(points: npt.NDArray[np.float64], roster: Sequence[PlayerInfo]) -> _Weeks:
        chosen = [index[info] for info in roster]
        positions = [info.position for info in roster]
        totals = _best_ball(points[:, None, chosen], positions, slots)[0][:, 0]
        return np.round(totals, 2)

    shares = _win_shares([lineups(final, roster) for roster in rosters], advancing)
    return [
        RosterRound(
            points=float(lineups(scored[None, :], roster)[0]),
            win=share,
            players_left=sum(rounds[info].left > 0 for info in roster),
        )
        for roster, share in zip(rosters, shares, strict=True)
    ]


def _win_shares(weeks: Sequence[npt.NDArray[np.float64]], advancing: int = 1) -> tuple[float, ...]:
    """Each roster's chance to finish in the top `advancing` in a run, spots at the cut
    split among the tied."""
    scores = np.vstack(weeks)
    ahead = (scores[None, :, :] > scores[:, None, :]).sum(axis=1)
    tied = (scores[None, :, :] == scores[:, None, :]).sum(axis=1)
    shares = np.clip((advancing - ahead) / tied, 0.0, 1.0)
    return tuple(float(share) for share in shares.mean(axis=1))


def _tail_mean(totals: npt.NDArray[np.float64]) -> float:
    """The average of the highest TAIL_SHARE of the totals."""
    count = max(1, round(len(totals) * TAIL_SHARE))
    return float(np.partition(totals, -count)[-count:].mean())


def _game_factor(samples: PlayoffSamples, rng: np.random.Generator) -> npt.NDArray[np.float64]:
    """A lognormal factor per game, the same for both teams in it; a team with no known
    opponent gets one of its own."""
    draws = rng.lognormal(-(GAME_SD**2) / 2, GAME_SD, size=samples.matchup.shape)
    own = np.arange(len(samples.teams))
    game = np.where(samples.opponent >= 0, np.minimum(own, samples.opponent), own)
    return np.take_along_axis(draws, game, axis=-1)


def _matchups(samples: PlayoffSamples, column: int) -> dict[str, Matchup | None]:
    """The easiest and toughest opponents his team meets in at least MATCHUP_SHOWN of its
    games."""
    if column < 0:
        return {}
    opponents = samples.opponent[:, :, column]
    known = samples.plays[:, :, column] & (opponents >= 0)
    if not known.any():
        return {}
    faced = opponents[known].astype(np.intp)
    count = np.bincount(faced, minlength=len(samples.teams))
    total = np.bincount(faced, samples.matchup[:, :, column][known], len(samples.teams))
    shown = [
        Matchup(samples.teams[i], float(total[i] / count[i]), float(count[i] / faced.size))
        for i in np.flatnonzero(count >= MATCHUP_SHOWN * faced.size)
    ]
    if not shown:
        return {}
    best = max(shown, key=lambda matchup: matchup.factor)
    worst = min(shown, key=lambda matchup: matchup.factor)
    return {"best_matchup": best, "worst_matchup": None if worst is best else worst}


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
