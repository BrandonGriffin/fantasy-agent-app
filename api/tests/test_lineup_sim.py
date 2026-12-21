import math
from datetime import UTC, datetime

import numpy as np
import pytest

from fantasy_api.best_ball.lineup_sim import (
    MATCHUP_MAX,
    MATCHUP_MIN,
    POINTS_CURVES,
    POINTS_CV,
    PRIOR_GAMES,
    FuturePick,
    PlayerPoints,
    PlayoffSamplesCache,
    _game_factor,
    adp_points,
    matchup_factor,
    playoff_samples,
    roster_seed,
    simulate_picks,
    with_form,
    with_injury,
)
from fantasy_api.best_ball.models import Platform
from fantasy_api.best_ball.odds import Forecast
from fantasy_api.best_ball.player_stats import PlayerForm, RecentForm
from fantasy_api.best_ball.seeding import HOME_FIELD, PlayoffGame, PlayoffRun, SeasonOdds
from fantasy_api.cache import Cached
from fantasy_api.sources.google_sheet import PlayerInfo

FOUR_ROUNDS = ("KC", "KC", "KC", "KC")


def run(*rounds: str | tuple[str, ...]) -> PlayoffRun:
    """A playoff where each round's teams are given; missing rounds have nobody playing."""
    teams = [frozenset((r,) if isinstance(r, str) else r) for r in rounds]
    return PlayoffRun(tuple(teams + [frozenset()] * (4 - len(teams))))


def player(name: str, position: str, team: str = "KC", adp: float | None = None) -> PlayerInfo:
    return PlayerInfo(name=name, position=position, nfl_team=team, adp=adp)


def pts(mean: float) -> PlayerPoints:
    return PlayerPoints(mean=mean, sd=POINTS_CV * mean)


def test_adp_points_fall_with_adp_rank_within_a_position() -> None:
    first = player("First QB", "QB", adp=3)
    second = player("Second QB", "QB", adp=40)
    undrafted = player("No ADP QB", "QB")
    zero = player("Underdog undrafted QB", "QB", adp=0)
    back = player("Only RB", "RB", adp=50)
    kicker = player("Kicker", "K", adp=1)

    guesses = adp_points([second, undrafted, zero, kicker, first, back])

    qb = POINTS_CURVES["QB"]
    assert guesses[first] == PlayerPoints(mean=qb.top, sd=POINTS_CV * qb.top)
    assert guesses[second].mean == pytest.approx(qb.floor + (qb.top - qb.floor) * math.exp(-1 / 12))
    assert guesses[undrafted].mean == qb.floor
    assert guesses[zero].mean == qb.floor
    assert guesses[back].mean == POINTS_CURVES["RB"].top
    assert kicker not in guesses


RECENT = RecentForm(games=4, mean=21.0, share=0.25, share_of="targets", usage=1.0)


def form(games: int, mean: float, variance: float, weight: float | None = None) -> PlayerForm:
    return PlayerForm(
        team="KC",
        games=games,
        weight=games if weight is None else weight,
        mean=mean,
        variance=variance,
        recent=RECENT,
    )


def test_season_form_pulls_the_guess_toward_it_by_its_weighted_games() -> None:
    guess = PlayerPoints(mean=10.0, sd=4.0)

    blended = with_form(guess, form(games=9, mean=20.0, variance=36.0, weight=6.0))

    weight = PRIOR_GAMES + 6
    assert blended.mean == pytest.approx((6 * 20 + PRIOR_GAMES * 10) / weight)
    assert blended.sd == pytest.approx(math.sqrt((6 * 36 + PRIOR_GAMES * 16) / weight))
    assert blended.season_games == 9
    assert blended.recent == RECENT


def test_without_season_games_the_guess_stands() -> None:
    guess = PlayerPoints(mean=10.0, sd=4.0)

    assert with_form(guess, None) is guess
    assert with_form(guess, form(games=0, mean=0.0, variance=0.0)) is guess


def test_ir_and_pup_count_as_out_unless_returning() -> None:
    healthy = PlayerPoints(mean=15.0, sd=6.0, season_games=9)

    out = with_injury(healthy, "IR", returning=False)
    back = with_injury(healthy, "IR", returning=True)
    pup = with_injury(healthy, "PUP", returning=False)
    questionable = with_injury(healthy, "Questionable", returning=False)

    assert (out.mean, out.sd, out.ruled_out, out.injury_status) == (0.0, 0.0, True, "IR")
    assert (back.mean, back.ruled_out, back.injury_status) == (15.0, False, "IR")
    assert pup.ruled_out
    assert (questionable.mean, questionable.ruled_out) == (15.0, False)
    assert with_injury(healthy, None, returning=False) == healthy


def test_a_player_counted_out_adds_nothing() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 20)
    injured = player("KC WR", "WR")
    per_game = {injured: with_injury(pts(20.0), "IR", returning=False)}

    [result] = simulate_picks(Platform.DRAFTKINGS, [], [injured], per_game, samples, seed=1)

    assert (result.points, result.counted, result.ruled_out) == (0.0, 0.0, True)


def test_a_candidate_whose_team_never_plays_adds_nothing() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)])
    out = player("Out QB", "QB", team="DAL")

    [result] = simulate_picks(Platform.DRAFTKINGS, [], [out], {out: pts(20.0)}, samples, seed=1)

    assert (result.points, result.counted, result.games) == (0.0, 0.0, 0.0)


def test_a_candidate_for_an_open_slot_counts_every_week_his_team_plays() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS), run("KC")])
    quarterback = player("KC QB", "QB")

    [result] = simulate_picks(
        Platform.DRAFTKINGS, [], [quarterback], {quarterback: pts(20.0)}, samples, seed=1
    )

    assert result.games == 2.5
    assert result.counted == 5 / 8
    assert result.points > 0
    assert (result.per_game, result.season_games, result.injury_status) == (20.0, 0, None)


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
    means = {info: pts(20.0) for info in roster} | {third_te: pts(4.0), second_rb: pts(20.0)}

    backup, starter = simulate_picks(
        Platform.DRAFTKINGS, roster, [third_te, second_rb], means, samples, seed=1
    )

    assert backup.counted < 0.1
    assert starter.counted > 0.3
    assert starter.points > 5 * backup.points


def test_an_underdog_receiver_fills_a_receiver_slot() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)])
    receiver = player("W/T", "W/T")

    [result] = simulate_picks(
        Platform.UNDERDOG, [], [receiver], {receiver: pts(15.0)}, samples, seed=1
    )

    assert result.counted == 1.0


def test_the_same_roster_gives_the_same_results() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS), run("KC", "KC")] * 50)
    roster = [player("QB", "QB")]
    candidates = [player("RB", "RB"), player("WR", "WR")]
    means = {info: pts(15.0) for info in [*roster, *candidates]}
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


def test_a_boom_or_bust_backup_adds_more_than_a_steady_one_with_the_same_mean() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 500)
    starter = player("Starter QB", "QB")
    steady = player("Steady QB", "QB")
    boom = player("Boom QB", "QB")
    per_game = {
        starter: PlayerPoints(mean=20.0, sd=2.0),
        steady: PlayerPoints(mean=17.0, sd=2.0),
        boom: PlayerPoints(mean=17.0, sd=12.0),
    }

    calm, spiky = simulate_picks(
        Platform.DRAFTKINGS, [starter], [steady, boom], per_game, samples, 1
    )

    assert spiky.points > 3 * calm.points
    assert spiky.counted > calm.counted


def kc_against(*opponents: str) -> PlayoffRun:
    """A playoff where KC is at home against each opponent in turn, the last on a neutral field."""
    games = tuple(
        (PlayoffGame("KC", opponent, neutral=week == 3),) for week, opponent in enumerate(opponents)
    )
    rounds = tuple(frozenset(("KC", opponent)) for opponent in opponents)
    return PlayoffRun(rounds + (frozenset(),) * (4 - len(rounds)), games)


def test_an_average_opponent_on_a_neutral_field_leaves_points_alone() -> None:
    assert matchup_factor(rating=5.0, margin=5.0) == pytest.approx(1.0)


def test_a_weaker_opponent_or_home_field_raises_the_factor_up_to_its_cap() -> None:
    against_average = matchup_factor(rating=0.0, margin=0.0)
    at_home = matchup_factor(rating=0.0, margin=HOME_FIELD)
    against_weak = matchup_factor(rating=0.0, margin=8.0)

    assert against_average < at_home < against_weak
    assert matchup_factor(rating=0.0, margin=40.0) == MATCHUP_MAX
    assert matchup_factor(rating=0.0, margin=-40.0) == MATCHUP_MIN


def test_samples_record_each_teams_opponent_and_matchup() -> None:
    ratings = {"KC": 6.0, "BUF": 4.0}
    samples = playoff_samples([kc_against("BUF", "BUF", "BUF", "BUF")], ratings)
    kc, buf = samples.teams.index("KC"), samples.teams.index("BUF")

    assert (samples.opponent[0, :, kc] == buf).all()
    assert (samples.opponent[0, :, buf] == kc).all()
    home = matchup_factor(6.0, 6.0 - 4.0 + HOME_FIELD)
    assert samples.matchup[0, 0, kc] == pytest.approx(home)
    assert samples.matchup[0, 0, buf] == pytest.approx(matchup_factor(4.0, -2.0 - HOME_FIELD))
    assert samples.matchup[0, 3, kc] == pytest.approx(matchup_factor(6.0, 2.0))
    assert (samples.matchup[0, :, samples.teams.index("DAL")] == 1.0).all()


def test_without_ratings_every_matchup_is_even() -> None:
    samples = playoff_samples([kc_against("BUF", "BUF", "BUF", "BUF")])

    assert (samples.matchup == 1.0).all()


def test_a_player_facing_a_weaker_team_averages_more_points() -> None:
    ratings = {"KC": 0.0, "BUF": 8.0, "NYG": -8.0}
    tough = playoff_samples([kc_against("BUF", "BUF", "BUF", "BUF")] * 300, ratings)
    easy = playoff_samples([kc_against("NYG", "NYG", "NYG", "NYG")] * 300, ratings)
    quarterback = player("KC QB", "QB")
    per_game = {quarterback: pts(20.0)}

    [hard] = simulate_picks(Platform.DRAFTKINGS, [], [quarterback], per_game, tough, seed=1)
    [soft] = simulate_picks(Platform.DRAFTKINGS, [], [quarterback], per_game, easy, seed=1)

    assert soft.points > 1.2 * hard.points
    assert hard.best_matchup is not None
    assert (hard.best_matchup.opponent, hard.best_matchup.share) == ("BUF", 1.0)
    assert hard.best_matchup.factor < 1
    assert hard.worst_matchup is None


def test_both_teams_in_a_game_share_its_swing() -> None:
    samples = playoff_samples([kc_against("BUF", "BUF", "BUF", "BUF")] * 200)
    kc, buf, dal = (samples.teams.index(team) for team in ("KC", "BUF", "DAL"))

    factor = _game_factor(samples, np.random.default_rng(1))

    assert (factor[:, :, kc] == factor[:, :, buf]).all()
    assert not (factor[:, :, kc] == factor[:, :, dal]).all()
    assert factor.mean() == pytest.approx(1.0, abs=0.01)


def test_the_easiest_and_toughest_likely_opponents_are_named() -> None:
    ratings = {"KC": 0.0, "BUF": 8.0, "NYG": -8.0, "MIA": 0.0}
    runs = [kc_against("BUF")] * 45 + [kc_against("NYG")] * 50 + [kc_against("MIA")] * 5
    samples = playoff_samples(runs, ratings)
    quarterback = player("KC QB", "QB")

    [result] = simulate_picks(
        Platform.DRAFTKINGS, [], [quarterback], {quarterback: pts(20.0)}, samples, seed=1
    )

    assert result.best_matchup is not None and result.worst_matchup is not None
    assert (result.best_matchup.opponent, result.best_matchup.share) == ("NYG", 0.5)
    assert (result.worst_matchup.opponent, result.worst_matchup.share) == ("BUF", 0.45)
    assert result.best_matchup.factor > 1 > result.worst_matchup.factor


def future(pick: int, info: PlayerInfo) -> tuple[FuturePick, PlayerInfo]:
    return FuturePick(pick=pick, name=info.name, position=info.position), info


def test_a_candidate_who_crowds_out_a_stronger_later_pick_adds_less() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 300)
    quarterback = player("QB", "QB")
    crowder, fits = player("Crowder", "WR"), player("Fits", "RB")
    strong, weak = player("Strong Later", "RB"), player("Weak Later", "TE")
    means = {info: pts(15.0) for info in [quarterback, crowder, fits]} | {
        strong: pts(20.0),
        weak: pts(2.0),
    }
    shared = [future(30, strong)]

    crowded, fine = simulate_picks(
        Platform.DRAFTKINGS,
        [quarterback],
        [crowder, fits],
        means,
        samples,
        seed=1,
        fills=[[future(30, weak)], [future(30, strong)]],
        base_fills=[shared, shared],
    )

    assert crowded.points < fine.points
    assert crowded.future == (FuturePick(30, "Weak Later", "TE"),)


def test_without_fills_a_candidate_is_scored_on_the_roster_as_it_is() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 50)
    roster = [player("QB", "QB")]
    candidate = player("RB", "RB")
    means = {roster[0]: pts(15.0), candidate: pts(15.0)}

    [plain] = simulate_picks(Platform.DRAFTKINGS, roster, [candidate], means, samples, seed=1)
    [empty] = simulate_picks(
        Platform.DRAFTKINGS, roster, [candidate], means, samples, 1, fills=[[]], base_fills=[[]]
    )

    assert plain == empty
    assert plain.future == ()


def test_a_spikier_player_adds_more_to_the_best_playoffs_than_a_steady_one() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 400)
    roster = [player("QB", "QB")]
    steady, spiky = player("Steady", "RB"), player("Spiky", "RB")
    means = {
        roster[0]: pts(15.0),
        steady: PlayerPoints(mean=12.0, sd=1.0),
        spiky: PlayerPoints(mean=12.0, sd=12.0),
    }

    calm, wild = simulate_picks(Platform.DRAFTKINGS, roster, [steady, spiky], means, samples, 1)

    assert calm.points == pytest.approx(wild.points, rel=0.1)
    assert wild.tail_points - wild.points > calm.tail_points - calm.points + 5.0


def test_a_roster_wins_the_pod_when_nobody_else_can_score() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 50)
    roster, candidate = [player("QB", "QB")], player("RB", "RB")
    benched = player("Benched", "WR", team="")
    means = {roster[0]: pts(15.0), candidate: pts(15.0), benched: pts(15.0)}

    [result] = simulate_picks(
        Platform.DRAFTKINGS, roster, [candidate], means, samples, seed=1, pods=[[[benched]]]
    )

    assert result.pod_win == 1.0


def test_only_wild_card_week_decides_the_pod() -> None:
    samples = playoff_samples([run("PHI", ("KC", "PHI"), ("KC", "PHI"), ("KC", "PHI"))] * 400)
    on_bye, playing = player("Bye Back", "RB", team="KC"), player("Wild Card Back", "RB", "PHI")
    rival = player("Rival", "RB", team="PHI")
    means = {info: pts(15.0) for info in [on_bye, playing, rival]}

    bye, wild_card = simulate_picks(
        Platform.DRAFTKINGS, [], [on_bye, playing], means, samples, 1, pods=[[[rival]]] * 2
    )

    assert bye.pod_win == 0.0
    assert wild_card.pod_win is not None
    assert 0.35 < wild_card.pod_win < 0.65


def test_without_a_pod_there_is_no_pod_win_chance() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 20)
    candidate = player("RB", "RB")

    [result] = simulate_picks(
        Platform.DRAFTKINGS, [], [candidate], {candidate: pts(10.0)}, samples, seed=1
    )

    assert result.pod_win is None


def test_every_pod_roster_gets_its_chance_to_win() -> None:
    samples = playoff_samples([run("PHI", ("KC", "PHI"), ("KC", "PHI"), ("KC", "PHI"))] * 400)
    mine = player("Wild Card Back", "RB", "PHI")
    rival, on_bye = player("Rival", "RB", team="PHI"), player("Bye Back", "RB", team="KC")
    means = {info: pts(15.0) for info in [mine, rival, on_bye]}

    [result] = simulate_picks(
        Platform.DRAFTKINGS, [], [mine], means, samples, 1, pods=[[[rival], [on_bye]]]
    )

    assert result.pod_win is not None
    rival_share, bye_share = result.pod_shares
    assert 0.35 < rival_share < 0.65
    assert bye_share == 0.0
    assert result.pod_win + rival_share + bye_share == pytest.approx(1.0)


def test_a_tie_is_split_among_the_rosters_tied_for_the_most() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 10)
    mine, benched, also_benched = (
        player("Benched", "WR", team=""),
        player("Also Benched", "WR", team=""),
        player("Still Benched", "WR", team=""),
    )
    means = {info: pts(10.0) for info in [mine, benched, also_benched]}

    [result] = simulate_picks(
        Platform.DRAFTKINGS, [], [mine], means, samples, 1, pods=[[[benched], [also_benched]]]
    )

    assert result.pod_win == pytest.approx(1 / 3)
    assert result.pod_shares == pytest.approx((1 / 3, 1 / 3))


def test_with_two_advancing_second_place_goes_through_too() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 20)
    mine, best, worst = player("Mine", "RB"), player("Best", "RB"), player("Worst", "RB")
    means = {mine: pts(20.0), best: pts(80.0), worst: pts(0.0)}
    pods = [[[best], [worst]]]

    [one] = simulate_picks(Platform.UNDERDOG, [], [mine], means, samples, 1, pods=pods)
    [two] = simulate_picks(Platform.UNDERDOG, [], [mine], means, samples, 1, pods=pods, advancing=2)

    assert one.pod_win is not None and one.pod_win < 0.5
    assert two.pod_win == 1.0
    assert two.pod_shares[1] == 0.0
    assert two.pod_win + sum(two.pod_shares) == pytest.approx(2.0)


def test_a_tie_at_the_cut_splits_the_spots_left() -> None:
    samples = playoff_samples([run(*FOUR_ROUNDS)] * 10)
    mine, tied, top = (
        player("Benched", "WR", team=""),
        player("Also Benched", "WR", team=""),
        player("Starter", "RB"),
    )
    means = {mine: pts(10.0), tied: pts(10.0), top: pts(15.0)}

    [result] = simulate_picks(
        Platform.UNDERDOG, [], [mine], means, samples, 1, pods=[[[tied], [top]]], advancing=2
    )

    assert result.pod_win == pytest.approx(0.5)
    assert result.pod_shares == pytest.approx((0.5, 1.0))
