import type { LeaderboardDashboard, LeagueCard, LeagueWeek } from './types'

export function weeks(
  points: number[],
  cutoff: number[],
  league: number[],
  ranks: number[] = [],
): LeagueWeek[] {
  return points.map((value, index) => ({
    week: index + 1,
    points: value,
    rank: ranks[index] ?? null,
    cutoff_points: cutoff[index],
    league_average: league[index],
  }))
}

export function card(overrides: Partial<LeagueCard> = {}): LeagueCard {
  return {
    league_id: 101,
    contest_name: 'NFL Best Ball $20M Millionaire [$3M to 1st] (Tournament)',
    link: 'https://www.draftkings.com/contest/gamecenter/101',
    league_size: 12,
    advancing_spots: 2,
    weeks_total: 14,
    weeks_remaining: 3,
    rank: 3,
    points: 1500,
    cutoff_rank: 2,
    cutoff_points: 1510,
    margin: -10,
    top_score: 1600,
    second_score: 1510,
    status: 'within_reach',
    advance_odds: 0.3,
    odds_history: [
      { week: 9, odds: 0.1 },
      { week: 10, odds: 0.2 },
      { week: 11, odds: 0.3 },
    ],
    weeks: weeks([100, 120, 140], [110, 100, 110], [105, 105, 105], [6, 3, 1]),
    minutes_remaining: null,
    default_minutes_remaining: null,
    prize_won: 0,
    watched_opponents: [],
    ...overrides,
  }
}

export function dashboard(leagues: LeagueCard[]): LeaderboardDashboard {
  return {
    season: 2026,
    fetched_at: '2026-11-24T18:29:39Z',
    simulations: 10000,
    leagues,
    missing: [],
  }
}
