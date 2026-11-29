export interface Pair {
  main: string
  secondary: string
}

export interface ComboCount extends Pair {
  rosters: number
  ideal: number
}

export interface RosterCombos {
  league_id: string
  combos: (Pair & { ideal: boolean })[]
}

export interface SkippedBlock {
  block: number
  sheet_row: number
  reason: string
}

export interface PlayoffCombos {
  fetched_at: string
  excluded: string[]
  combos: ComboCount[]
  gaps: Pair[]
  rosters: RosterCombos[]
  skipped: SkippedBlock[]
}

export type Platform = 'DraftKings' | 'Underdog'

export interface PairImpact extends Pair {
  rosters: number
  need_before: number
  need_after: number
  ideal: boolean
  value: number
}

export interface Suggestion {
  name: string
  position: string
  nfl_team: string
  adp: number | null
  score: number
  impacts: PairImpact[]
}

export interface SuggestionsRequest {
  platform: Platform
  picks: string[]
  taken: string[]
  exclude: string[]
}

export interface SuggestionsResponse {
  fetched_at: string
  unknown: string[]
  suggestions: Suggestion[]
}
