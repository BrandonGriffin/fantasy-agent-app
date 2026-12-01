from pathlib import Path

import pytest
from league_db import ME, set_weekly_ranks, write_league, write_live_contests

from fantasy_api.best_ball.leaderboard_dashboard import (
    AT_RISK_BELOW,
    WITHIN_REACH_FROM,
    build_dashboard,
    card_status,
)
from fantasy_api.best_ball.league_store import load_season, top_weeks

OPPONENTS = [f"user{n:02d}" for n in range(1, 12)]


def twelve_team_league(path: Path, league_id: int, my_total: float, **kwargs: object) -> None:
    totals = [(ME, my_total)] + [(user, 1500.0 - 20 * n) for n, user in enumerate(OPPONENTS)]
    weekly = {user: [total / 10] * 10 for user, total in totals}
    write_league(path, league_id, totals, weekly, **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("rank", "margin", "odds", "remaining", "status"),
    [
        (1, 80.0, 0.95, 3, "safe"),
        (2, 5.0, AT_RISK_BELOW - 0.01, 3, "at_risk"),
        (3, -5.0, WITHIN_REACH_FROM, 3, "within_reach"),
        (8, -200.0, 0.01, 3, "out"),
        (2, 1.0, 0.1, 0, "safe"),
        (3, -1.0, 0.9, 0, "out"),
        (2, 40.0, None, 1, "at_risk"),
        (2, 90.0, None, 4, "at_risk"),
        (2, 120.0, None, 1, "safe"),
        (3, -90.0, None, 4, "within_reach"),
    ],
)
def test_card_status(
    rank: int, margin: float, odds: float | None, remaining: int, status: str
) -> None:
    assert card_status(rank, margin, 2, odds, remaining) == status


def test_a_card_measures_me_against_the_first_team_out(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    twelve_team_league(db, 101, my_total=1490.0, my_odds=[(9, 0.4), (10, 0.55)])
    write_live_contests(
        db,
        [{"ContestId": 101, "TimeRemaining": 240, "DefaultTimeRemaining": 1200, "TokensWon": 20.0}],
    )
    season = load_season(db, ME)
    assert season is not None

    [card] = build_dashboard(season, ME, ["USER05"], runs=2000).leagues

    assert (card.rank, card.points) == (2, 1490.0)
    assert (card.cutoff_rank, card.cutoff_points) == (3, 1480.0)
    assert card.margin == 10.0
    assert (card.top_score, card.second_score) == (1500.0, 1490.0)
    assert (card.weeks_total, card.weeks_remaining) == (14, 4)
    assert card.link == "https://www.draftkings.com/contest/gamecenter/101"
    assert [(p.week, p.odds) for p in card.odds_history] == [(9, 0.4), (10, 0.55)]
    assert (card.minutes_remaining, card.default_minutes_remaining) == (240, 1200)
    assert card.prize_won == 20.0
    assert card.watched_opponents == ["user05"]
    assert card.advance_odds is not None and 0.0 < card.advance_odds < 1.0


def test_a_league_missing_from_the_live_contests_has_won_nothing(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    twelve_team_league(db, 101, my_total=1490.0)
    write_live_contests(db, [])
    season = load_season(db, ME)
    assert season is not None

    [card] = build_dashboard(season, ME, runs=200).leagues

    assert card.prize_won == 0.0


def test_a_card_measures_me_against_the_last_team_in_when_im_out(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    twelve_team_league(db, 101, my_total=1300.0)
    season = load_season(db, ME)
    assert season is not None

    [card] = build_dashboard(season, ME, runs=2000).leagues

    assert card.rank == 11
    assert (card.cutoff_rank, card.cutoff_points) == (2, 1480.0)
    assert card.margin == -180.0
    assert card.status == "out"


def test_each_week_has_my_points_rank_the_cutoff_and_the_league_average(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    totals = [(ME, 300.0), ("user01", 290.0), ("user02", 280.0)]
    weekly = {ME: [100.0, 200.0], "user01": [140.0, 150.0], "user02": [180.0, 100.0]}
    write_league(db, 101, totals, weekly, weeks_total=4, advancing_spots=1)
    set_weekly_ranks(db, 101, ME, [3, 1])
    season = load_season(db, ME)
    assert season is not None

    [card] = build_dashboard(season, ME, runs=100).leagues

    assert [w.model_dump() for w in card.weeks] == [
        {"week": 1, "points": 100.0, "rank": 3, "cutoff_points": 140.0, "league_average": 160.0},
        {"week": 2, "points": 200.0, "rank": 1, "cutoff_points": 150.0, "league_average": 125.0},
    ]


def test_leagues_without_my_standings_are_listed_as_missing(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    twelve_team_league(db, 101, my_total=1490.0)
    write_league(db, 102, [("user01", 100.0), ("user02", 90.0)], {})
    season = load_season(db, ME)
    assert season is not None

    dashboard = build_dashboard(season, ME, runs=100)

    assert [card.league_id for card in dashboard.leagues] == [101]
    assert dashboard.missing == [102]
    assert dashboard.season == 2026


def test_only_the_latest_season_is_loaded(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    twelve_team_league(db, 101, my_total=1490.0, season=2025)
    twelve_team_league(db, 201, my_total=1490.0)
    season = load_season(db, ME)
    assert season is not None

    assert [league.league_id for league in season.leagues] == [201]


def test_an_empty_database_has_no_season(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    write_live_contests(db, [])

    assert load_season(db, ME) is None


def test_top_weeks_are_the_best_single_scores(tmp_path: Path) -> None:
    db = tmp_path / "bestball.sqlite3"
    write_league(
        db, 101, [(ME, 300.0), ("user01", 290.0)], {ME: [90.0, 210.0], "user01": [190.0, 100.0]}
    )

    best = top_weeks(db, limit=2, contest_name=None, username=None)
    mine = top_weeks(db, limit=5, contest_name=None, username=ME)

    assert [(w.username, w.points, w.week) for w in best] == [(ME, 210.0, 2), ("user01", 190.0, 1)]
    assert [w.points for w in mine] == [210.0, 90.0]
