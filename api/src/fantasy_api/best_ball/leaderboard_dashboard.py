"""One card per regular-season league: where I stand against the cutoff, my advance odds and
how each week went.

Built only from what league_store reads out of SQLite. Lookback-based numbers (form, movers,
risers) are left to the page, which gets every week and can recompute them for any lookback
without another request.
"""

import math
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from fantasy_api.best_ball.advance_odds import (
    SIMULATIONS,
    WeeklyStats,
    simulate,
    team_inputs,
    weekly_stats,
)
from fantasy_api.best_ball.league_store import SeasonData, Standing, StoredLeague

CardStatus = Literal["safe", "at_risk", "within_reach", "out"]

AT_RISK_BELOW = 0.8  # advancing, but less likely than this to stay there
WITHIN_REACH_FROM = 0.15  # not advancing, but at least this likely to get there
ONE_WEEK_GAP = 50.0  # about one good week of points; the bubble when a league has no odds


class OddsPoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    week: int
    odds: float


class LeagueWeek(BaseModel):
    model_config = ConfigDict(frozen=True)

    week: int
    points: float | None  # mine
    rank: int | None  # mine, that week
    cutoff_points: float | None  # the team I'm measured against, that week
    league_average: float | None  # the other teams' average, that week


class LeagueCard(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    league_id: int
    contest_name: str
    link: str
    league_size: int
    advancing_spots: int
    weeks_total: int | None
    weeks_remaining: int | None
    rank: int
    points: float
    cutoff_rank: int
    cutoff_points: float
    margin: float  # my points minus the cutoff team's: a cushion when positive
    top_score: float
    second_score: float
    status: CardStatus
    advance_odds: float | None
    odds_history: list[OddsPoint]
    weeks: list[LeagueWeek]
    minutes_remaining: int | None
    default_minutes_remaining: int | None
    prize_won: float  # dollars at my current rank, from DraftKings' live contests list
    watched_opponents: list[str]


class LeaderboardDashboard(BaseModel):
    model_config = ConfigDict(frozen=True, json_schema_serialization_defaults_required=True)

    season: int
    fetched_at: datetime | None
    simulations: int
    leagues: list[LeagueCard]
    missing: list[int]  # stored leagues without saved standings that include me


def season_prior(season: SeasonData) -> WeeklyStats | None:
    return weekly_stats(
        [
            week.points
            for league in season.leagues
            for weeks in league.scores.values()
            for week in weeks
        ]
    )


def card_status(
    rank: int,
    margin: float,
    advancing_spots: int,
    odds: float | None,
    weeks_remaining: int | None,
) -> CardStatus:
    advancing = rank <= advancing_spots
    if weeks_remaining == 0:
        return "safe" if advancing else "out"
    if odds is not None:
        if advancing:
            return "at_risk" if odds < AT_RISK_BELOW else "safe"
        return "within_reach" if odds >= WITHIN_REACH_FROM else "out"
    bubble = ONE_WEEK_GAP * math.sqrt(max(weeks_remaining or 1, 1))
    if advancing:
        return "at_risk" if margin <= bubble else "safe"
    return "within_reach" if -margin <= bubble else "out"


def _cutoff(standings: Sequence[Standing], mine: Standing, spots: int) -> Standing:
    rank = spots + 1 if mine.rank <= spots else spots
    return standings[min(rank, len(standings)) - 1]


def _weeks(league: StoredLeague, username: str, cutoff: str) -> list[LeagueWeek]:
    by_week: dict[int, dict[str, float]] = {}
    ranks: dict[int, int | None] = {}
    for user, weeks in league.scores.items():
        for week in weeks:
            by_week.setdefault(week.week, {})[user] = week.points
            if user == username:
                ranks[week.week] = week.rank
    result = []
    for number in sorted(by_week):
        points = by_week[number]
        others = [value for user, value in points.items() if user != username]
        result.append(
            LeagueWeek(
                week=number,
                points=points.get(username),
                rank=ranks.get(number),
                cutoff_points=points.get(cutoff),
                league_average=sum(others) / len(others) if others else None,
            )
        )
    return result


def _odds(
    league: StoredLeague, username: str, prior: WeeklyStats | None, runs: int
) -> float | None:
    if prior is None or league.weeks_total is None or league.weeks_finalized is None:
        return None
    totals = {standing.username: standing.points for standing in league.standings}
    stats = {
        user: stats
        for user, weeks in league.scores.items()
        if (stats := weekly_stats([week.points for week in weeks])) is not None
    }
    remaining = max(league.weeks_total - league.weeks_finalized, 0)
    odds = simulate(
        team_inputs(totals, stats, prior),
        remaining,
        league.advancing_spots,
        runs=runs,
        seed=league.league_id,
    )
    return odds.get(username)


def build_dashboard(
    season: SeasonData,
    username: str,
    watched: Sequence[str] = (),
    *,
    runs: int = SIMULATIONS,
) -> LeaderboardDashboard:
    prior = season_prior(season)
    watched_lower = {name.lower() for name in watched}
    cards = []
    missing = []
    for league in season.leagues:
        mine = next((s for s in league.standings if s.username == username), None)
        if mine is None:
            missing.append(league.league_id)
            continue
        spots = league.advancing_spots
        cutoff = _cutoff(league.standings, mine, spots)
        margin = round(mine.points - cutoff.points, 2)
        remaining = (
            max(league.weeks_total - league.weeks_finalized, 0)
            if league.weeks_total is not None and league.weeks_finalized is not None
            else None
        )
        odds = _odds(league, username, prior, runs)
        scores = sorted((s.points for s in league.standings), reverse=True)
        cards.append(
            LeagueCard(
                league_id=league.league_id,
                contest_name=league.contest_name,
                link=f"https://www.draftkings.com/contest/gamecenter/{mine.contest_key}",
                league_size=league.league_size,
                advancing_spots=spots,
                weeks_total=league.weeks_total,
                weeks_remaining=remaining,
                rank=mine.rank,
                points=mine.points,
                cutoff_rank=cutoff.rank,
                cutoff_points=cutoff.points,
                margin=margin,
                top_score=scores[0],
                second_score=scores[1] if len(scores) > 1 else scores[0],
                status=card_status(mine.rank, margin, spots, odds, remaining),
                advance_odds=odds,
                odds_history=[OddsPoint(week=w, odds=o) for w, o in league.my_odds],
                weeks=_weeks(league, username, cutoff.username),
                minutes_remaining=league.time_remaining,
                default_minutes_remaining=league.default_time_remaining,
                prize_won=league.prize_won,
                watched_opponents=[
                    s.username for s in league.standings if s.username.lower() in watched_lower
                ],
            )
        )
    return LeaderboardDashboard(
        season=season.season,
        fetched_at=season.fetched_at,
        simulations=runs,
        leagues=cards,
        missing=missing,
    )
