"""Simulate the rest of the NFL season and the playoffs to estimate each team's odds.

Each remaining game is decided by a projected home margin: the Vegas spread when there is
one, otherwise the difference in team ratings plus HOME_FIELD. A margin becomes a win
probability through a normal distribution with SPREAD_SD points of spread, the usual
spread-to-moneyline rule of thumb.

Ratings are a simple rating system (SRS): the rating gap between two teams is their
expected margin on a neutral field, fit by least squares to this season's margins (each
capped at MARGIN_CAP so one blowout doesn't swamp a rating).

Seeding follows the NFL format: four division winners take seeds 1-4 by record, the best
three other teams take 5-7, and only the 1 seed gets the first-round bye. Ties go through
the tiebreakers that usually decide them: head-to-head, division record (for teams in one
division), conference record, then a coin flip. When a step narrows a tie of three or more
without settling it, the steps start over for the teams still tied, as the NFL's do.
Common games, strength of victory and the rest are left out.

Once the regular season is over the real seeds are known, so a Bracket replaces the seeding.
Its finished games keep their winners and its listed games use their spreads; the rest are
still simulated. Ratings stay fit to the regular season: one playoff game says little.
"""

import random
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from statistics import NormalDist

from fantasy_api.best_ball.combos import AFC, NFC

HOME_FIELD = 1.5
SPREAD_SD = 13.5
MARGIN_CAP = 21
_RATING_ITERATIONS = 200
_MARGIN_TO_WIN = NormalDist(0, SPREAD_SD)

DIVISIONS: Mapping[str, tuple[str, ...]] = {
    "AFC East": ("BUF", "MIA", "NE", "NYJ"),
    "AFC North": ("BAL", "CIN", "CLE", "PIT"),
    "AFC South": ("HOU", "IND", "JAX", "TEN"),
    "AFC West": ("DEN", "KC", "LAC", "LV"),
    "NFC East": ("DAL", "NYG", "PHI", "WAS"),
    "NFC North": ("CHI", "DET", "GB", "MIN"),
    "NFC South": ("ATL", "CAR", "NO", "TB"),
    "NFC West": ("ARI", "LAR", "SEA", "SF"),
}
_DIVISION_OF = {team: name for name, teams in DIVISIONS.items() for team in teams}


@dataclass(frozen=True)
class Game:
    week: int
    home: str
    away: str
    home_score: int | None = None  # both scores are None until the game is played
    away_score: int | None = None
    spread: float | None = None  # points the home team is favored by; negative for underdogs
    neutral: bool = False  # e.g. an international game: no home field

    @property
    def played(self) -> bool:
        return self.home_score is not None and self.away_score is not None


@dataclass(frozen=True)
class LiveGame:
    game: Game
    left: float  # share of regulation still to play: 1 before kickoff, 0 once it's final


@dataclass(frozen=True)
class Bracket:
    """The real playoff field, known once the regular season is over."""

    afc: tuple[str, ...]  # the seven seeds, 1 seed first
    nfc: tuple[str, ...]
    games: tuple[Game, ...] = ()  # those with both teams known; week is the round, 1 to 4


@dataclass(frozen=True)
class Result:
    home: str
    away: str
    home_share: float  # 1 for a home win, 0 for an away win, 0.5 for a tie


@dataclass(frozen=True)
class TeamOdds:
    playoffs: float
    division: float
    bye: float
    super_bowl: float  # reaches the Super Bowl
    champion: float  # wins it


@dataclass(frozen=True)
class PlayoffGame:
    home: str
    away: str
    neutral: bool = False  # the Super Bowl


@dataclass(frozen=True)
class PlayoffRun:
    rounds: tuple[frozenset[str], ...]  # teams playing in the Wild Card, Divisional,
    # Conference and Super Bowl rounds
    games: tuple[tuple[PlayoffGame, ...], ...] = ()  # each round's games; empty if unknown


@dataclass(frozen=True)
class SeasonOdds:
    runs: int
    teams: dict[str, TeamOdds]
    super_bowls: dict[tuple[str, str], float]  # (AFC team, NFC team) -> odds of that matchup


def win_probability(margin: float) -> float:
    """Odds the team projected to win by `margin` points actually wins."""
    return _MARGIN_TO_WIN.cdf(margin)


def fit_ratings(games: Iterable[Game]) -> dict[str, float]:
    """SRS ratings from played games, averaging 0 over the teams that have played."""
    margins: dict[str, list[tuple[str, float]]] = {}
    for game in games:
        if game.home_score is None or game.away_score is None:
            continue
        margin = max(-MARGIN_CAP, min(MARGIN_CAP, game.home_score - game.away_score))
        net = margin - (0 if game.neutral else HOME_FIELD)
        margins.setdefault(game.home, []).append((game.away, net))
        margins.setdefault(game.away, []).append((game.home, -net))

    ratings = {team: 0.0 for team in AFC | NFC | margins.keys()}
    if not margins:
        return ratings
    for _ in range(_RATING_ITERATIONS):
        # Gauss-Seidel: each update uses the ratings already updated this sweep, which keeps
        # a two-team league from flipping back and forth forever.
        for team, results in margins.items():
            ratings[team] = sum(net + ratings[opponent] for opponent, net in results) / len(results)
        mean = sum(ratings[team] for team in margins) / len(margins)
        for team in margins:
            ratings[team] -= mean
    return ratings


@dataclass
class _Records:
    """Points (a win is 1, a tie 0.5) and games, overall and against each opponent."""

    points: defaultdict[str, float] = field(default_factory=lambda: defaultdict(float))
    games: Counter[str] = field(default_factory=Counter)
    vs_points: defaultdict[tuple[str, str], float] = field(
        default_factory=lambda: defaultdict(float)
    )
    vs_games: Counter[tuple[str, str]] = field(default_factory=Counter)

    def add(self, result: Result) -> None:
        home, away = result.home, result.away
        self.points[home] += result.home_share
        self.points[away] += 1 - result.home_share
        self.games[home] += 1
        self.games[away] += 1
        self.vs_points[home, away] += result.home_share
        self.vs_points[away, home] += 1 - result.home_share
        self.vs_games[home, away] += 1
        self.vs_games[away, home] += 1

    def copy(self) -> _Records:
        return _Records(
            defaultdict(float, self.points),
            Counter(self.games),
            defaultdict(float, self.vs_points),
            Counter(self.vs_games),
        )

    def overall(self, team: str) -> float:
        return _pct(self.points[team], self.games[team])

    def against(self, team: str, opponents: Iterable[str]) -> tuple[float, int]:
        points = 0.0
        games = 0
        for opponent in opponents:
            points += self.vs_points[team, opponent]
            games += self.vs_games[team, opponent]
        return points, games


def _pct(points: float, games: float) -> float:
    # Points are whole or half wins, and IEEE division rounds correctly, so equal records
    # (10-6 and 5-3, say) always give exactly equal floats.
    return points / games if games else 0.0


def seed_conference(
    conference: Collection[str], results: Iterable[Result], rng: random.Random
) -> list[str]:
    """The conference's seven playoff teams, 1 seed first."""
    records = _Records()
    for result in results:
        records.add(result)
    return _seed(conference, records, rng)


def _seed(conference: Collection[str], records: _Records, rng: random.Random) -> list[str]:
    divisions = [teams for teams in DIVISIONS.values() if set(teams) <= set(conference)]
    winners = [_rank(teams, records, rng)[0] for teams in divisions]
    others = sorted(set(conference) - set(winners))
    return _rank(winners, records, rng) + _rank(others, records, rng)[:3]


def _rank(teams: Iterable[str], records: _Records, rng: random.Random) -> list[str]:
    remaining = sorted(teams)
    pct = {team: records.overall(team) for team in remaining}
    order = []
    while remaining:
        best = _best(remaining, pct, records, rng)
        order.append(best)
        remaining.remove(best)
    return order


def _best(
    teams: Sequence[str], pct: Mapping[str, float], records: _Records, rng: random.Random
) -> str:
    top = max(pct[team] for team in teams)
    tied = [team for team in teams if pct[team] == top]
    while len(tied) > 1:
        narrowed = _break_tie(tied, records)
        if narrowed is None:
            return rng.choice(tied)
        tied = narrowed
    return tied[0]


def _break_tie(tied: Sequence[str], records: _Records) -> list[str] | None:
    """The teams that come out ahead on the first tiebreaker that separates any, or None."""
    steps = [_head_to_head]
    if len({_DIVISION_OF.get(team) for team in tied}) == 1:
        steps.append(_division_record)
    steps.append(_conference_record)
    for step in steps:
        values = {team: step(team, tied, records) for team in tied}
        if None in values.values():
            continue
        best = max(v for v in values.values() if v is not None)
        ahead = [team for team in tied if values[team] == best]
        if len(ahead) < len(tied):
            return ahead
    return None


def _head_to_head(team: str, tied: Sequence[str], records: _Records) -> float | None:
    points, games = records.against(team, [other for other in tied if other != team])
    return _pct(points, games) if games else None


def _division_record(team: str, tied: Sequence[str], records: _Records) -> float | None:
    rivals = [other for other in DIVISIONS[_DIVISION_OF[team]] if other != team]
    return _pct(*records.against(team, rivals))


def _conference_record(team: str, tied: Sequence[str], records: _Records) -> float | None:
    conference = AFC if team in AFC else NFC
    return _pct(*records.against(team, conference - {team}))


def simulate(
    games: Sequence[Game],
    runs: int,
    rng: random.Random,
    ratings: Mapping[str, float] | None = None,
    bracket: Bracket | None = None,
) -> SeasonOdds:
    """Play out the remaining games and the playoffs `runs` times and count the outcomes."""
    ratings = fit_ratings(games) if ratings is None else ratings
    played, remaining = _season(games, ratings)
    known = _known_games(bracket)

    playoffs: Counter[str] = Counter()
    division: Counter[str] = Counter()
    bye: Counter[str] = Counter()
    finalists: Counter[str] = Counter()
    champions: Counter[str] = Counter()
    matchups: Counter[tuple[str, str]] = Counter()

    for _ in range(runs):
        afc, nfc = _play_season(played, remaining, rng, bracket)
        for seeds in (afc, nfc):
            playoffs.update(seeds)
            division.update(seeds[:4])
            bye[seeds[0]] += 1
        [afc_champion] = _conference_bracket(afc, ratings, rng, known).alive[-1]
        [nfc_champion] = _conference_bracket(nfc, ratings, rng, known).alive[-1]
        finalists.update((afc_champion, nfc_champion))
        matchups[afc_champion, nfc_champion] += 1
        final = PlayoffGame(afc_champion, nfc_champion, neutral=True)
        afc_wins = rng.random() < _home_odds(final, ratings, known)
        champions[afc_champion if afc_wins else nfc_champion] += 1

    return SeasonOdds(
        runs=runs,
        teams={
            team: TeamOdds(
                playoffs=playoffs[team] / runs,
                division=division[team] / runs,
                bye=bye[team] / runs,
                super_bowl=finalists[team] / runs,
                champion=champions[team] / runs,
            )
            for team in sorted(AFC | NFC)
        },
        super_bowls={pair: count / runs for pair, count in sorted(matchups.items())},
    )


def playoff_runs(
    games: Sequence[Game],
    runs: int,
    rng: random.Random,
    ratings: Mapping[str, float] | None = None,
    bracket: Bracket | None = None,
) -> list[PlayoffRun]:
    """Play out the remaining games and the playoffs `runs` times, keeping who played whom.

    Draws the same random numbers as simulate, so the same seed gives the same brackets.
    """
    ratings = fit_ratings(games) if ratings is None else ratings
    played, remaining = _season(games, ratings)
    known = _known_games(bracket)
    results = []
    for _ in range(runs):
        afc, nfc = _play_season(played, remaining, rng, bracket)
        afc_bracket = _conference_bracket(afc, ratings, rng, known)
        nfc_bracket = _conference_bracket(nfc, ratings, rng, known)
        [afc_champion] = afc_bracket.alive[-1]
        [nfc_champion] = nfc_bracket.alive[-1]
        results.append(
            PlayoffRun(
                rounds=(
                    frozenset(afc[1:] + nfc[1:]),
                    *(
                        frozenset(a + n)
                        for a, n in zip(afc_bracket.alive, nfc_bracket.alive, strict=True)
                    ),
                ),
                games=(
                    *(a + n for a, n in zip(afc_bracket.games, nfc_bracket.games, strict=True)),
                    (PlayoffGame(afc_champion, nfc_champion, neutral=True),),
                ),
            )
        )
    return results


def _season(
    games: Sequence[Game], ratings: Mapping[str, float]
) -> tuple[_Records, list[tuple[Game, float]]]:
    """Records from the games played, and each remaining game with the home team's odds."""
    played = _Records()
    remaining: list[tuple[Game, float]] = []
    for game in games:
        if game.home_score is not None and game.away_score is not None:
            share = 1.0 if game.home_score > game.away_score else 0.0
            if game.home_score == game.away_score:
                share = 0.5
            played.add(Result(game.home, game.away, share))
        else:
            margin = game.spread if game.spread is not None else _projected(game, ratings)
            remaining.append((game, win_probability(margin)))
    return played, remaining


def _play_season(
    played: _Records,
    remaining: Sequence[tuple[Game, float]],
    rng: random.Random,
    bracket: Bracket | None,
) -> tuple[list[str], list[str]]:
    """The AFC and NFC seeds: the bracket's, or those after one random finish to the season."""
    if bracket is not None:
        return list(bracket.afc), list(bracket.nfc)
    records = played.copy()
    for game, home_wins in remaining:
        records.add(Result(game.home, game.away, 1.0 if rng.random() < home_wins else 0.0))
    return _seed(AFC, records, rng), _seed(NFC, records, rng)


type _KnownGames = Mapping[frozenset[str], Game]


def _known_games(bracket: Bracket | None) -> _KnownGames:
    """The bracket's games by who plays; two teams can only meet once in a postseason."""
    games = bracket.games if bracket is not None else ()
    return {frozenset((game.home, game.away)): game for game in games}


def _home_odds(matchup: PlayoffGame, ratings: Mapping[str, float], known: _KnownGames) -> float:
    """The home team's odds: 0 or 1 once it's played, then the spread, then the ratings."""
    game = known.get(frozenset((matchup.home, matchup.away)))
    if game is not None:
        side = 1 if game.home == matchup.home else -1
        if game.home_score is not None and game.away_score is not None:
            return 1.0 if side * (game.home_score - game.away_score) > 0 else 0.0
        if game.spread is not None:
            return win_probability(side * game.spread)
    home_field = 0.0 if matchup.neutral else HOME_FIELD
    return win_probability(ratings[matchup.home] - ratings[matchup.away] + home_field)


def _projected(game: Game, ratings: Mapping[str, float]) -> float:
    home_field = 0 if game.neutral else HOME_FIELD
    return ratings[game.home] - ratings[game.away] + home_field


@dataclass(frozen=True)
class _Bracket:
    alive: list[list[str]]  # the four in the Divisional round, the two in the final, the champion
    games: list[tuple[PlayoffGame, ...]]  # the Wild Card, Divisional and conference final games


def _conference_bracket(
    seeds: Sequence[str],
    ratings: Mapping[str, float],
    rng: random.Random,
    known: _KnownGames,
) -> _Bracket:
    """Play the bracket: 2v7, 3v6, 4v5; the 1 seed meets the lowest seed left.

    The better seed is at home in every game.
    """
    games: list[list[PlayoffGame]] = [[], [], []]

    def winner(round_: int, home: str, away: str) -> str:
        game = PlayoffGame(home, away)
        games[round_].append(game)
        return home if rng.random() < _home_odds(game, ratings, known) else away

    alive = [seeds[0]] + [winner(0, seeds[i], seeds[7 - i]) for i in (1, 2, 3)]
    alive.sort(key=seeds.index)
    semifinal = [winner(1, alive[0], alive[3]), winner(1, alive[1], alive[2])]
    semifinal.sort(key=seeds.index)
    champion = winner(2, semifinal[0], semifinal[1])
    return _Bracket([alive, semifinal, [champion]], [tuple(round_) for round_ in games])
