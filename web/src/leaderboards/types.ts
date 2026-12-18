export type CardStatus = 'safe' | 'at_risk' | 'within_reach' | 'out'

export interface OddsPoint {
  week: number
  odds: number
}

export interface LeagueWeek {
  week: number
  points: number | null
  rank: number | null
  cutoff_points: number | null
  league_average: number | null
}

export interface LeagueCard {
  league_id: number
  contest_name: string
  link: string
  league_size: number
  advancing_spots: number
  weeks_total: number | null
  weeks_remaining: number | null
  rank: number
  points: number
  cutoff_rank: number
  cutoff_points: number
  margin: number
  top_score: number
  second_score: number
  status: CardStatus
  advance_odds: number | null
  odds_history: OddsPoint[]
  weeks: LeagueWeek[]
  minutes_remaining: number | null
  default_minutes_remaining: number | null
  prize_won: number
  watched_opponents: string[]
}

export interface LeaderboardDashboard {
  season: number
  fetched_at: string | null
  simulations: number
  leagues: LeagueCard[]
  missing: number[]
}

export interface TopWeekScore {
  username: string
  points: number
  week: number
  weekly_rank: number | null
  league_id: number
  contest_name: string
  league_size: number | null
  mine: boolean
}

export interface TopWeeksResponse {
  scores: TopWeekScore[]
}

export interface SyncStatus {
  state: 'idle' | 'running' | 'done' | 'failed'
  started_at: string | null
  finished_at: string | null
  message: string | null
  leagues: number
  weeks_added: number
  odds_weeks_added: number
  requests: number
  failures: string[]
}

export interface AdvancementResult {
  teams: number
  advanced: number
  written: number
  not_final: number
  not_stored: number
}

export interface UnderdogTournament {
  name: string
  round_title: string | null
  status: string | null
  advancing_spots: number | null
  entries: number | null
  captured: number
  advancing: number
  advancing_source: 'payouts' | 'teams'
  payouts: number | null
  payout_per_team: number | null
}

export interface UnderdogTeam {
  draft_id: string
  link: string
  tournament: string
  title: string
  draft_type: string | null
  drafted_at: string | null
  place: number | null
  points: number | null
  advancing: boolean
  payout: number
  margin: number | null
}

export interface UnderdogBoard {
  captured_at: string | null
  tournaments: UnderdogTournament[]
  teams: UnderdogTeam[]
}

export interface DraftersTournament {
  name: string
  entries: number
  advancing: number
  payouts: number
  entrants: number | null
  best_place: number | null
}

export interface DraftersTeam {
  league_id: number
  tournament: string
  place: number | null
  entrants: number | null
  points: number | null
  payout: number
}

export interface DraftersBoard {
  captured_at: string | null
  updated_at: string | null
  tournaments: DraftersTournament[]
  teams: DraftersTeam[]
}

export interface DraftersImport {
  teams: number
  unrecognized: number
}

export interface UnderdogImport {
  tournaments: number
  teams: number
  pods: number
  unrecognized: number
}

export interface PodTeam {
  rank: number
  username: string
  points: number
  minutes_remaining: number | null
  mine: boolean
}

export interface PodCard {
  contest_id: number
  contest_name: string
  entry_name: string | null
  link: string
  entrants: number
  rank: number | null
  points: number | null
  leader_points: number | null
  margin: number | null
  leading: boolean | null
  minutes_remaining: number | null
  max_minutes_remaining: number | null
  fetched_at: string | null
  teams: PodTeam[]
}

export interface RoundBoard {
  round: number
  fetched_at: string | null
  pods: PodCard[]
}
