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
