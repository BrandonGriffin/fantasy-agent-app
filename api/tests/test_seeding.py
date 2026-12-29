import random

import pytest

from fantasy_api.best_ball.combos import AFC, NFC
from fantasy_api.best_ball.seeding import (
    DIVISIONS,
    HOME_FIELD,
    MARGIN_CAP,
    Bracket,
    Game,
    Result,
    fit_ratings,
    playoff_runs,
    seed_conference,
    simulate,
    win_probability,
)

# Records come from games against OUT, a team outside the league, so they change no real
# team's record and no conference record.
OUT = "OUT"

# AFC wins out of 17.
# Division winners: BUF (East), PIT (North), HOU (South), KC (West).
AFC_WINS = {
    "BUF": 14, "MIA": 13, "PIT": 12, "BAL": 11, "HOU": 10, "KC": 9, "IND": 8, "DEN": 7,
    "LAC": 6, "JAX": 5, "CIN": 4, "CLE": 3, "TEN": 2, "LV": 1, "NE": 0, "NYJ": 0,
}  # fmt: skip
NFC_WINS = {
    "PHI": 14, "DAL": 13, "DET": 12, "GB": 11, "TB": 10, "SF": 9, "MIN": 8, "LAR": 7,
    "SEA": 6, "NO": 5, "CHI": 4, "ATL": 3, "CAR": 2, "ARI": 1, "NYG": 0, "WAS": 0,
}  # fmt: skip


def results_against(team: str, opponent: str, wins: int, losses: int) -> list[Result]:
    return [Result(home=team, away=opponent, home_share=1.0)] * wins + [
        Result(home=team, away=opponent, home_share=0.0)
    ] * losses


def records(wins: dict[str, int], opponent: str, games: int = 17) -> list[Result]:
    return [r for team, w in wins.items() for r in results_against(team, opponent, w, games - w)]


def played(results: list[Result], week: int = 1) -> list[Game]:
    """Games with final scores matching each result (a 7-point win, or a 20-20 tie)."""
    games = []
    for r in results:
        home, away = (27, 20) if r.home_share == 1 else (20, 27) if r.home_share == 0 else (20, 20)
        games.append(Game(week=week, home=r.home, away=r.away, home_score=home, away_score=away))
    return games


def test_divisions_cover_all_32_teams_once() -> None:
    teams = [team for division in DIVISIONS.values() for team in division]

    assert sorted(teams) == sorted(AFC | NFC)
    assert all(len(division) == 4 for division in DIVISIONS.values())


def test_division_winners_take_seeds_1_to_4_and_the_best_others_5_to_7() -> None:
    seeds = seed_conference(AFC, records(AFC_WINS, OUT), random.Random(1))

    assert seeds == ["BUF", "PIT", "HOU", "KC", "MIA", "BAL", "IND"]


def test_head_to_head_breaks_a_two_team_tie() -> None:
    # BAL and MIA both finish 11-6; BAL won their game.
    results = records({**AFC_WINS, "MIA": 11, "BAL": 10}, OUT, games=16)
    results.append(Result(home="BAL", away="MIA", home_share=1.0))

    seeds = seed_conference(AFC, results, random.Random(1))

    assert seeds[4:6] == ["BAL", "MIA"]


def test_division_record_breaks_a_division_tie_when_head_to_head_is_split() -> None:
    wins = {team: w for team, w in AFC_WINS.items() if team not in {"BUF", "MIA"}}
    results = records(wins, OUT)
    # BUF and MIA both finish 10-4 and split their two games; MIA also loses to NE.
    results += results_against("BUF", OUT, 7, 3) + results_against("MIA", OUT, 8, 2)
    results += [
        Result(home="BUF", away="MIA", home_share=1.0),
        Result(home="MIA", away="BUF", home_share=1.0),
        Result(home="BUF", away="NYJ", home_share=1.0),
        Result(home="BUF", away="NE", home_share=1.0),
        Result(home="NE", away="MIA", home_share=1.0),
        Result(home="MIA", away="NYJ", home_share=1.0),
    ]

    seeds = seed_conference(AFC, results, random.Random(1))

    assert seeds[0] == "BUF"
    assert "MIA" in seeds[4:]


def test_conference_record_breaks_a_tie_between_teams_that_did_not_play() -> None:
    wins = {**AFC_WINS, "MIA": 11}
    results = records(wins, OUT)
    # Swap one of BAL's wins over OUT for a win over an AFC team: same 11-6, better AFC record.
    results.remove(Result(home="BAL", away=OUT, home_share=1.0))
    results.remove(Result(home="NYJ", away=OUT, home_share=0.0))
    results.append(Result(home="BAL", away="NYJ", home_share=1.0))

    seeds = seed_conference(AFC, results, random.Random(1))

    assert seeds[4:6] == ["BAL", "MIA"]


def test_ties_count_as_half_a_win() -> None:
    results = records({**AFC_WINS, "IND": 7}, OUT, games=16)
    results += [Result(home="IND", away=OUT, home_share=0.5)]  # IND 7-8-1 beats DEN 7-10
    results = [r for r in results if r.home != "DEN"] + results_against("DEN", OUT, 7, 10)

    seeds = seed_conference(AFC, results, random.Random(1))

    assert seeds[6] == "IND"


def test_a_dead_even_tie_is_a_reproducible_coin_flip() -> None:
    results = records({**AFC_WINS, "MIA": 11}, OUT)

    first = [seed_conference(AFC, results, random.Random(seed))[4:6] for seed in range(20)]
    again = [seed_conference(AFC, results, random.Random(seed))[4:6] for seed in range(20)]

    assert first == again
    assert {tuple(pair) for pair in first} == {("BAL", "MIA"), ("MIA", "BAL")}


def test_win_probability_turns_a_projected_margin_into_odds() -> None:
    assert win_probability(0) == pytest.approx(0.5)
    assert win_probability(7) == pytest.approx(1 - win_probability(-7))
    assert 0.65 < win_probability(7) < 0.75


def test_ratings_fit_margins_net_of_home_field() -> None:
    games = [Game(week=1, home="KC", away="BUF", home_score=30, away_score=20)]

    ratings = fit_ratings(games)

    assert ratings["KC"] - ratings["BUF"] == pytest.approx(10 - HOME_FIELD)
    assert sum(ratings.values()) == pytest.approx(0)


def test_ratings_cap_blowouts() -> None:
    games = [Game(week=1, home="KC", away="BUF", home_score=70, away_score=0)]

    ratings = fit_ratings(games)

    assert ratings["KC"] - ratings["BUF"] == pytest.approx(MARGIN_CAP - HOME_FIELD)


def test_ratings_ignore_games_not_played_yet() -> None:
    assert fit_ratings([Game(week=18, home="KC", away="BUF")]) == {team: 0.0 for team in AFC | NFC}


SEASON = played(records(AFC_WINS, OUT) + records(NFC_WINS, OUT))


def test_a_finished_season_gives_certain_seeding_odds() -> None:
    odds = simulate(SEASON, runs=200, rng=random.Random(7))

    assert odds.runs == 200
    assert odds.teams["BUF"].bye == 1.0
    assert odds.teams["PHI"].bye == 1.0
    assert odds.teams["IND"].playoffs == 1.0
    assert odds.teams["DEN"].playoffs == 0.0
    assert odds.teams["DEN"].super_bowl == 0.0


def test_super_bowl_matchups_add_up_to_each_teams_super_bowl_odds() -> None:
    odds = simulate(SEASON, runs=500, rng=random.Random(7))

    assert sum(odds.super_bowls.values()) == pytest.approx(1.0)
    for team in ("BUF", "KC", "PHI"):
        appearances = sum(p for pair, p in odds.super_bowls.items() if team in pair)
        assert odds.teams[team].super_bowl == pytest.approx(appearances)
    assert all(afc in AFC and nfc in NFC for afc, nfc in odds.super_bowls)


def test_a_remaining_game_with_a_spread_decides_the_bye_at_those_odds() -> None:
    # BUF and MIA are both 13-3 with their week-18 game left; the winner gets the 1 seed.
    wins = {**AFC_WINS, "BUF": 13}
    season = played(records(wins, OUT, games=16) + records(NFC_WINS, OUT))
    season.append(Game(week=18, home="BUF", away="MIA", spread=3.0))

    odds = simulate(season, runs=4000, rng=random.Random(11))

    assert odds.teams["BUF"].bye == pytest.approx(win_probability(3.0), abs=0.03)
    assert odds.teams["BUF"].bye + odds.teams["MIA"].bye == pytest.approx(1.0)


def test_without_a_spread_the_game_uses_the_ratings() -> None:
    wins = {**AFC_WINS, "BUF": 13}
    season = played(records(wins, OUT, games=16) + records(NFC_WINS, OUT))
    season.append(Game(week=18, home="BUF", away="MIA"))
    ratings = {team: 0.0 for team in AFC | NFC} | {"BUF": 20.0, "MIA": -20.0}

    odds = simulate(season, runs=500, rng=random.Random(11), ratings=ratings)

    assert odds.teams["BUF"].bye > 0.98


def test_the_same_seed_gives_the_same_odds() -> None:
    first = simulate(SEASON, runs=300, rng=random.Random(3))
    second = simulate(SEASON, runs=300, rng=random.Random(3))

    assert first == second


def test_playoff_runs_keep_which_teams_play_each_round() -> None:
    runs = playoff_runs(SEASON, runs=200, rng=random.Random(7))

    assert len(runs) == 200
    for run in runs:
        wild_card, divisional, conference, super_bowl = run.rounds
        assert len(wild_card) == 12
        assert {"BUF", "PHI"} <= divisional and not {"BUF", "PHI"} & wild_card
        assert len(divisional) == 8 and divisional - {"BUF", "PHI"} <= wild_card
        assert len(conference) == 4 and conference <= divisional
        assert len(super_bowl) == 2 and super_bowl <= conference
        assert len(super_bowl & AFC) == 1
    assert all("DEN" not in team for run in runs for team in run.rounds)


def test_playoff_runs_reach_the_super_bowl_as_often_as_the_odds_say() -> None:
    runs = playoff_runs(SEASON, runs=500, rng=random.Random(7))
    odds = simulate(SEASON, runs=500, rng=random.Random(7))

    for team in ("BUF", "KC", "PHI"):
        share = sum(team in run.rounds[3] for run in runs) / len(runs)
        assert share == pytest.approx(odds.teams[team].super_bowl, abs=0.06)


def test_playoff_runs_keep_each_game_with_the_better_seed_at_home() -> None:
    runs = playoff_runs(SEASON, runs=200, rng=random.Random(7))

    for run in runs:
        assert [len(games) for games in run.games] == [6, 4, 2, 1]
        for teams, games in zip(run.rounds, run.games, strict=True):
            assert {team for game in games for team in (game.home, game.away)} == teams
        [super_bowl] = run.games[3]
        assert super_bowl.neutral
        assert not any(game.neutral for games in run.games[:3] for game in games)
        assert all(game.away not in {"BUF", "PHI"} for game in run.games[1])


AFC_SEEDS = ("BUF", "DEN", "JAX", "CIN", "KC", "PIT", "NE")
NFC_SEEDS = ("SF", "CHI", "CAR", "NYG", "DET", "MIN", "SEA")


def playoff_game(round_: int, home: str, away: str, home_wins: bool) -> Game:
    scores = (24, 17) if home_wins else (17, 24)
    return Game(week=round_, home=home, away=away, home_score=scores[0], away_score=scores[1])


def test_a_bracket_replaces_the_simulated_seeds() -> None:
    bracket = Bracket(afc=AFC_SEEDS, nfc=NFC_SEEDS)

    odds = simulate(SEASON, runs=200, rng=random.Random(7), bracket=bracket)

    assert {team for team, o in odds.teams.items() if o.playoffs == 1} == {*AFC_SEEDS, *NFC_SEEDS}
    assert all(o.playoffs in (0, 1) for o in odds.teams.values())
    assert odds.teams["BUF"].bye == odds.teams["SF"].bye == 1


def test_finished_playoff_games_keep_their_winners() -> None:
    upsets = (
        playoff_game(1, "DEN", "NE", home_wins=False),
        playoff_game(1, "JAX", "PIT", home_wins=True),
        playoff_game(1, "CIN", "KC", home_wins=False),
    )
    bracket = Bracket(afc=AFC_SEEDS, nfc=NFC_SEEDS, games=upsets)

    runs = playoff_runs(SEASON, runs=100, rng=random.Random(7), bracket=bracket)

    for run in runs:
        assert run.rounds[1] & set(AFC_SEEDS) == {"BUF", "JAX", "KC", "NE"}
        divisional = {(game.home, game.away) for game in run.games[1]}
        assert {("BUF", "NE"), ("JAX", "KC")} <= divisional


def test_a_listed_playoff_game_uses_its_spread_whoever_is_listed_at_home() -> None:
    sure_thing = Game(week=4, home="SF", away="BUF", spread=100.0, neutral=True)
    ratings = {team: 0.0 for team in AFC | NFC} | {"BUF": 60.0, "SF": 60.0}
    bracket = Bracket(afc=AFC_SEEDS, nfc=NFC_SEEDS, games=(sure_thing,))

    odds = simulate(SEASON, runs=200, rng=random.Random(7), ratings=ratings, bracket=bracket)

    assert odds.teams["BUF"].super_bowl == odds.teams["SF"].super_bowl == 1
    assert odds.teams["SF"].champion == 1
