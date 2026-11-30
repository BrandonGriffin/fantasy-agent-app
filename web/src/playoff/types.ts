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
  value: number
  can_wait: boolean
  ownership: number | null
  exposure: number
  on_bye: boolean
  wild_card_gain: number
  score: number
  impacts: PairImpact[]
}

export interface SuggestionsRequest {
  platform: Platform
  picks: string[]
  taken: string[]
  exclude: string[]
  byes: string[]
  value_weight: number
  later_pick?: number
}

export interface SuggestionsResponse {
  fetched_at: string
  unknown: string[]
  suggestions: Suggestion[]
  ownership_fetched_at: string | null
  wild_card: WildCardLineup
  roster: RosterGrid
}

export interface RosterSpot {
  name: string
  position: string
  nfl_team: string
}

export interface GridRow {
  slot: string
  players: RosterSpot[]
}

export interface RosterGrid {
  teams: string[]
  rows: GridRow[]
  needs: string[]
}

export interface WildCardLineup {
  filled: number
  slots: number
  bye_players: number
  bye_cap: number
}

export interface EnteredDraft {
  contest_key: string
  entry_key: string
  tournament_name: string | null
  draft_group_id: number
  in_sheet: boolean
}

export interface DraftsResponse {
  drafts: EnteredDraft[]
}

export interface LivePick {
  overall: number
  round: number
  name: string
  nfl_team: string
  drafter: string
  mine: boolean
}

export interface LiveDraft {
  state: string
  next_pick_deadline: string | null
  picks: LivePick[]
  my_upcoming_picks: number[]
}

export interface SheetFill {
  sheet_row: number | null
  written: number
  error: string | null
}

export interface LiveDraftResponse {
  contest_key: string
  entry_key: string
  draft: LiveDraft
  sheet: SheetFill | null
}
