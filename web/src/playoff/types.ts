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

export interface ComboHealth extends Pair {
  rosters: number
  best: number | null
  coverage: number
  super_bowl_odds: number | null
  thin: number
}

export interface PlayoffCombos {
  fetched_at: string
  excluded: string[]
  combos: ComboCount[]
  gaps: Pair[]
  rosters: RosterCombos[]
  skipped: SkippedBlock[]
  health?: ComboHealth[]
}

export type Platform = 'DraftKings' | 'Underdog'

export interface PairImpact extends Pair {
  open?: boolean
  rosters: number
  need_before: number
  need_after: number
  ideal: boolean
  value: number
  super_bowl_odds: number | null
}

export interface Matchup {
  opponent: string
  factor: number
  share: number
}

export interface RecentForm {
  games: number
  mean: number
  share: number | null
  share_of: string
  usage: number
}

export interface FuturePick {
  pick: number
  name: string
  position: string
}

export interface PlayerSim {
  points: number
  counted: number
  games: number
  per_game: number
  season_games: number
  injury_status: string | null
  best_matchup?: Matchup | null
  worst_matchup?: Matchup | null
  recent?: RecentForm | null
  ruled_out?: boolean
  future?: FuturePick[]
  pod_win?: number | null
  tail_points?: number
}

export interface Clash {
  team: string
  wild_card: number
  divisional: number
}

export interface ScoreParts {
  value: number
  combo: number
  open_pair: number
  wild_card: number
  points: number
  pod: number
  upside: number
  bye_factor: number
  wait_factor: number
  clash_factor?: number
  second_bye_factor?: number
  trend_factor?: number
  overlap_factor: number
}

export interface AdpTrend {
  rise: number
  last_rise: number
  history: { taken_at: string; adp: number }[]
}

export interface Suggestion {
  name: string
  position: string
  nfl_team: string
  adp: number | null
  value: number
  can_wait: boolean
  availability?: number | null
  ownership: number | null
  exposure: number
  field_ownership: number | null
  on_bye: boolean
  wild_card_gain: number
  capped: string | null
  simulation: PlayerSim | null
  combo?: number
  teammates?: number
  stack_factor?: number
  teams?: number
  team_factor?: number
  super_bowl_overlap?: number | null
  clashes?: Clash[]
  second_bye?: { team: string; odds: number } | null
  adp_trend?: AdpTrend | null
  parts?: ScoreParts
  score: number
  impacts: PairImpact[]
}

export interface PositionLimit {
  min: number
  max: number
}

export interface SuggestionsRequest {
  platform: Platform
  picks: string[]
  taken: string[]
  exclude: string[]
  byes: string[]
  value_weight: number
  odds_weight: number
  adjustments: Record<string, number>
  later_pick?: number
  position_limits?: Record<string, PositionLimit>
  simulation_weight?: number
  complete_bonus?: number
  ideal_bonus?: number
  wild_card_bonus?: number
  can_wait_factor?: number
  bye_over_cap_factor?: number
  teammate_factor?: number
  new_team_factor?: number
  returning?: string[]
  upcoming_picks?: number[]
  pod_weight?: number
  ceiling_weight?: number
  overlap_factor?: number
  clash_factor?: number
  second_bye_factor?: number
  trend_weight?: number
  contest_key?: string
  board?: BoardEntry[]
  pod_size?: number
  advancing?: number
  pod_win?: number
}

export interface BoardEntry {
  overall: number
  name: string
  mine: boolean
}

export interface BoardPick {
  overall: number
  round: number
  seat: number
  name: string
  position: string
  nfl_team: string
  matched: boolean
  mine: boolean
}

export interface BoardResponse {
  teams: number
  picks: BoardPick[]
  next_pick: number
  my_upcoming_picks: number[]
  unmatched: string[]
  draft_id: string | null
  saved: boolean
  sheet: SheetFill | null
}

export interface SuggestionsResponse {
  fetched_at: string
  unknown: string[]
  suggestions: Suggestion[]
  ownership_fetched_at: string | null
  field_drafts: number
  wild_card: WildCardLineup
  roster: RosterGrid
  super_bowl_odds_fetched_at: string | null
  simulation_runs: number | null
  pod_opponents?: number
  other_drafts?: number
  super_bowl_exposure?: SuperBowlExposure[]
  availability_picks: number
  stats_through_week: number | null
  pod_win?: number | null
}

export interface PodPick {
  overall: number
  name: string
  position: string
  nfl_team: string
  simulated: boolean
  points: number | null
}

export interface PodRoster {
  slot: number
  drafter: string | null
  mine: boolean
  pod_win: number | null
  wild_card_players: number | null
  picks: PodPick[]
  points: number | null
  players_left: number | null
}

export interface RoundScore {
  round: number
  name: string
  finished: boolean
  points: number
  place: number
  margin: number | null
  players_left: number
}

export interface LaterRound {
  round: number
  name: string
  advancing: number
  pod_size: number
  pod_win: number | null
  score: RoundScore | null
  pod: PodRoster[]
}

export interface RoundPodResponse {
  rosters: number
  included_yours: boolean
  unmatched: string[]
}

export interface DraftHistoryEntry {
  contest_key: string
  platform: Platform
  league_name: string
  entry_fee_cents: number | null
  draft_date: string
  state: string | null
  picks: number
  rounds: number
  advancing: number
  pod_size: number
  pod_win: number | null
  drafted: number | null
  drafted_at: string | null
  wild_card_players: number | null
  pod_wild_card_players: number | null
  pod: PodRoster[]
  score: RoundScore | null
  later: LaterRound[]
}

export interface DraftHistory {
  drafts: DraftHistoryEntry[]
  simulation_runs: number | null
  stats_through_week: number | null
}

export interface SuperBowlExposure {
  afc: string
  nfc: string
  odds: number
  rosters: number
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
  entry_fee: number | null
  draft_group_id: number
  in_sheet: boolean
  state: string | null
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
  draft_speed?: string | null
}

export type DraftSpeed = 'Fast' | 'Slow'

export interface LiveDraftResponse {
  contest_key: string
  entry_key: string
  draft: LiveDraft
  sheet: SheetFill | null
}

export interface TeamOdds {
  team: string
  conference: 'AFC' | 'NFC'
  rating: number
  adjustment: number
  playoffs: number
  division: number
  bye: number
  super_bowl: number
  champion: number
}

export interface MatchupOdds {
  afc: string
  nfc: string
  odds: number
}

export interface PlayoffOdds {
  fetched_at: string
  season: number
  runs: number
  games_left: number
  adjustments: Record<string, number>
  teams: TeamOdds[]
  super_bowls: MatchupOdds[]
}

export interface PlayerPrice {
  name: string
  position: string
  nfl_team: string
  dk_adp: number
  ud_adp: number
  dk_share: number
  ud_share: number
  edge: number
  dk_exposure: number
  ud_exposure: number
  capped: boolean
}

export interface TeamPrice {
  nfl_team: string
  players: number
  edge: number
  dk_per_roster: number
  ud_per_roster: number
}

export interface SitePrices {
  fetched_at: string
  players: PlayerPrice[]
  teams: TeamPrice[]
  position_gaps: Record<string, number>
  dk_rosters: number
  ud_rosters: number
}
