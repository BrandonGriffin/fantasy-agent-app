import { Fragment, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ApiError, fetchSuggestions } from './api'
import BoardPaste, { type BoardSettings } from './BoardPaste'
import { BONUS_SLIDERS, type Bonuses, bonusText, DEFAULT_BONUSES, loadBonuses } from './bonuses'
import { DEFAULT_LIMITS, type PlatformLimits, POSITIONS, RECEIVER } from './limits'
import LiveDraftPicker from './LiveDraftPicker'
import MyTeam from './MyTeam'
import { topReason } from './topReasons'
import type {
  AdpTrend,
  BoardEntry,
  BoardResponse,
  LiveDraftResponse,
  PairImpact,
  Platform,
  PlayerSim,
  RosterGrid,
  Suggestion,
  SuggestionsResponse,
  SuperBowlExposure,
} from './types'

const DRAFT_KEY = 'playoff-draft-in-progress'
const REASONS_SHOWN = 3
const TOP_REASONS = 3
const FUTURE_SHOWN = 4
const CLASH_SHOWN = 0.05
const DEFAULT_VALUE_WEIGHT = 1
const MAX_VALUE_WEIGHT = 3
const DEFAULT_ODDS_WEIGHT = 1
const DEFAULT_SIMULATION_WEIGHT = 1
const MAX_SIMULATION_WEIGHT = 3
const DEFAULT_POD_WEIGHT = 1
const MAX_POD_WEIGHT = 3
const DEFAULT_CEILING_WEIGHT = 1
const MAX_CEILING_WEIGHT = 3
const FORM_ID = 'draft-helper-form'
const FILTERS: Record<Platform, string[]> = {
  DraftKings: ['All', ...POSITIONS.DraftKings],
  Underdog: ['All', ...POSITIONS.Underdog],
}
const FLEX_POSITIONS = ['RB', 'WR', 'TE', RECEIVER]

interface Draft {
  platform: Platform
  picks: string
  taken: string
  fromDraftKings: boolean
  fromBoard: boolean
  board: BoardEntry[]
  podSize: number
  advancing: number
  contestKey: string
  upcomingPicks: number[]
  valueWeight: number
  oddsWeight: number
  laterPick: string
  returning: string
  simulationWeight: number
  podWeight: number
  ceilingWeight: number
  bonuses: Bonuses
}

const EMPTY_DRAFT: Draft = {
  platform: 'DraftKings',
  picks: '',
  taken: '',
  fromDraftKings: false,
  fromBoard: false,
  board: [],
  podSize: 6,
  advancing: 1,
  contestKey: '',
  upcomingPicks: [],
  valueWeight: DEFAULT_VALUE_WEIGHT,
  oddsWeight: DEFAULT_ODDS_WEIGHT,
  laterPick: '',
  returning: '',
  simulationWeight: DEFAULT_SIMULATION_WEIGHT,
  podWeight: DEFAULT_POD_WEIGHT,
  ceilingWeight: DEFAULT_CEILING_WEIGHT,
  bonuses: DEFAULT_BONUSES,
}

const DEFAULT_WEIGHTS = {
  valueWeight: DEFAULT_VALUE_WEIGHT,
  oddsWeight: DEFAULT_ODDS_WEIGHT,
  simulationWeight: DEFAULT_SIMULATION_WEIGHT,
  podWeight: DEFAULT_POD_WEIGHT,
  ceilingWeight: DEFAULT_CEILING_WEIGHT,
  bonuses: DEFAULT_BONUSES,
}

type Result =
  | { status: 'idle' }
  | { status: 'finished' }
  | { status: 'loading' }
  | { status: 'loaded'; data: SuggestionsResponse }
  | { status: 'error'; message: string }

function loadDraft(): Draft {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? 'null')
    if (typeof saved !== 'object' || saved === null) return EMPTY_DRAFT
    const {
      platform,
      picks,
      taken,
      fromDraftKings,
      fromBoard,
      board,
      podSize,
      advancing,
      contestKey,
      upcomingPicks,
      valueWeight,
      oddsWeight,
      laterPick,
      returning,
      simulationWeight,
      podWeight,
      ceilingWeight,
      simulate,
      bonuses,
    } = saved as Partial<Record<keyof Draft | 'simulate', unknown>>
    return {
      platform: platform === 'Underdog' ? 'Underdog' : 'DraftKings',
      picks: typeof picks === 'string' ? picks : '',
      taken: typeof taken === 'string' ? taken : '',
      fromDraftKings: fromDraftKings === true,
      fromBoard: fromBoard === true,
      board: Array.isArray(board) ? board.filter(isBoardEntry) : [],
      podSize: Number.isInteger(podSize) && (podSize as number) >= 2 ? (podSize as number) : 6,
      advancing:
        Number.isInteger(advancing) && (advancing as number) >= 1 ? (advancing as number) : 1,
      contestKey: typeof contestKey === 'string' ? contestKey : '',
      upcomingPicks: Array.isArray(upcomingPicks)
        ? upcomingPicks.filter((pick): pick is number => Number.isInteger(pick) && pick > 0)
        : [],
      valueWeight:
        typeof valueWeight === 'number' && valueWeight >= 0 && valueWeight <= MAX_VALUE_WEIGHT
          ? valueWeight
          : DEFAULT_VALUE_WEIGHT,
      oddsWeight:
        typeof oddsWeight === 'number' && oddsWeight >= 0 && oddsWeight <= 1
          ? oddsWeight
          : DEFAULT_ODDS_WEIGHT,
      laterPick: typeof laterPick === 'string' ? laterPick : '',
      returning: typeof returning === 'string' ? returning : '',
      simulationWeight:
        typeof simulationWeight === 'number' &&
        simulationWeight >= 0 &&
        simulationWeight <= MAX_SIMULATION_WEIGHT
          ? simulationWeight
          : simulate === false
            ? 0
            : DEFAULT_SIMULATION_WEIGHT,
      podWeight:
        typeof podWeight === 'number' && podWeight >= 0 && podWeight <= MAX_POD_WEIGHT
          ? podWeight
          : DEFAULT_POD_WEIGHT,
      ceilingWeight:
        typeof ceilingWeight === 'number' &&
        ceilingWeight >= 0 &&
        ceilingWeight <= MAX_CEILING_WEIGHT
          ? ceilingWeight
          : DEFAULT_CEILING_WEIGHT,
      bonuses: loadBonuses(bonuses),
    }
  } catch {
    return EMPTY_DRAFT
  }
}

function isBoardEntry(entry: unknown): entry is BoardEntry {
  if (typeof entry !== 'object' || entry === null) return false
  const { overall, name, mine } = entry as Record<string, unknown>
  return Number.isInteger(overall) && typeof name === 'string' && typeof mine === 'boolean'
}

function saveDraft(draft: Draft) {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(draft))
  } catch {
    // Storage can be unavailable (private windows); the draft just won't be remembered.
  }
}

function lines(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
}

function reason(impact: PairImpact): string {
  const odds = impact.super_bowl_odds === null ? '' : ` · ${oddsPercent(impact.super_bowl_odds)} SB`
  return `${combo(impact)}${odds}`
}

function combo(impact: PairImpact): string {
  const pair = `${impact.main} → ${impact.secondary}`
  if (impact.ideal) return `Both QBs for ${pair}`
  if (impact.need_after === 0) {
    return `Completes ${pair} (${impact.rosters === 0 ? 'gap' : `have ${impact.rosters}`})`
  }
  return `${pair}: ${impact.need_before} → ${impact.need_after} away`
}

function oddsPercent(share: number): string {
  if (share > 0 && share < 0.005) return '<1%'
  return `${Math.round(share * 100)}%`
}

function percent(share: number): string {
  return `${Math.round(share * 100)}%`
}

function ownershipTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], {
    hour: 'numeric',
    minute: '2-digit',
  })
}

function players(count: number): string {
  return `${count} ${count === 1 ? 'player' : 'players'}`
}

function drafts(count: number): string {
  return count === 1 ? '1 finished draft' : `${count} finished drafts`
}

function stackReason({ nfl_team, teammates, stack_factor }: Suggestion): string | null {
  if (stack_factor === undefined || stack_factor >= 1) return null
  return `You already have ${teammates ?? 0} ${nfl_team} players: score × ${stack_factor.toFixed(2)}`
}

function teamReason({ nfl_team, teams, team_factor }: Suggestion): string | null {
  if (team_factor === undefined || team_factor >= 1) return null
  const count = teams ?? 0
  return `You already have ${count} teams; ${nfl_team} would be team ${count + 1}: score × ${team_factor.toFixed(2)}`
}

function wildCardReason(gain: number): string {
  return `+${gain} Wild Card ${gain === 1 ? 'starter' : 'starters'}`
}

function simulationReason(simulation: PlayerSim): string {
  const { counted, games, points, per_game, season_games, injury_status, ruled_out } = simulation
  const form =
    season_games > 0
      ? `${per_game.toFixed(1)} pts/game (${season_games} ${season_games === 1 ? 'game' : 'games'} this season)`
      : `${per_game.toFixed(1)} pts/game (ADP guess)`
  return [
    `In your lineup ${percent(counted)} of playoff weeks`,
    `${games.toFixed(1)} games`,
    `+${points.toFixed(1)} pts`,
    form,
    ...(injury_status
      ? [ruled_out ? `${injury_status}: counted as out for the playoffs` : injury_status]
      : []),
  ].join(' · ')
}

function podReason({ pod_win }: PlayerSim, opponents: number, advancing: number): string | null {
  if (pod_win == null) return null
  const finish = advancing > 1 ? `Finishes top ${advancing} in your pod` : 'Wins your pod'
  return `${finish} in ${percent(pod_win)} of Wild Card weeks against the other ${opponents} rosters`
}

function podChance(advancing: number): string {
  return advancing > 1 ? `top-${advancing} chance` : 'win chance'
}

function ceilingReason({ points, tail_points }: PlayerSim): string | null {
  if (tail_points === undefined || tail_points <= points) return null
  return `+${tail_points.toFixed(1)} pts in your best 10% of playoffs (+${points.toFixed(1)} on average)`
}

function clashReasons({ nfl_team, clashes = [], parts }: Suggestion): string[] {
  const met = (round: 'wild_card' | 'divisional') =>
    clashes
      .filter((clash) => clash[round] >= CLASH_SHOWN)
      .sort((a, b) => b[round] - a[round])
      .map((clash) => `your ${clash.team} ${percent(clash[round])}`)
      .join(', ')
  const first = met('wild_card')
  const second = met('divisional')
  const factor = parts?.clash_factor ?? 1
  const discount = factor < 1 ? `: score × ${factor.toFixed(2)}` : ''
  return [
    ...(first ? [`${nfl_team} could play ${first} in round 1, and one goes home${discount}`] : []),
    ...(second ? [`${nfl_team} could play ${second} in round 2`] : []),
  ]
}

function secondByeReasons({ nfl_team, second_bye, parts }: Suggestion): string[] {
  if (!second_bye || second_bye.odds < CLASH_SHOWN) return []
  const factor = parts?.second_bye_factor ?? 1
  const discount = factor < 1 ? `: score × ${factor.toFixed(2)}` : ''
  return [
    `${nfl_team} and your ${second_bye.team} both have a bye in ${percent(second_bye.odds)} of playoffs, and neither scores in round 1${discount}`,
  ]
}

function trendText({ rise }: AdpTrend): string {
  if (Math.abs(rise) < 0.05) return '–'
  return `${rise > 0 ? '▲' : '▼'} ${Math.abs(rise).toFixed(1)}`
}

function trendReason({ adp_trend, parts }: Suggestion): string | null {
  if (!adp_trend || Math.abs(adp_trend.rise) < 0.05) return null
  const { rise, history } = adp_trend
  const day = (iso: string) =>
    new Date(iso).toLocaleDateString([], { month: 'short', day: 'numeric' })
  const points = history.map(({ taken_at, adp }) => `${adp.toFixed(1)} (${day(taken_at)})`)
  const factor = parts?.trend_factor ?? 1
  const scaled = factor === 1 ? '' : `: score × ${factor.toFixed(2)}`
  return `ADP ${rise > 0 ? 'rising' : 'falling'}, ${points.join(' → ')}${scaled}`
}

function overlapReason(
  { nfl_team, super_bowl_overlap }: Suggestion,
  otherDrafts: number,
  factor: number,
): string | null {
  if (super_bowl_overlap == null || super_bowl_overlap === 0 || otherDrafts === 0) return null
  const discount = 1 - super_bowl_overlap * (1 - factor)
  return `When ${nfl_team} makes the Super Bowl, ${percent(super_bowl_overlap)} of your other ${otherDrafts} drafts already have 3+ players in it: score × ${discount.toFixed(2)}`
}

function exposureLine(exposure: SuperBowlExposure[], otherDrafts: number): string {
  const matchups = exposure.map(
    ({ afc, nfc, odds, rosters }) => `${afc}–${nfc} ${percent(odds)}: ${rosters}`,
  )
  return `Your other ${otherDrafts} drafts with 3+ players in the likeliest Super Bowls: ${matchups.join(' · ')}`
}

function futureReason({ future }: PlayerSim): string | null {
  if (!future || future.length === 0) return null
  const shown = future
    .slice(0, FUTURE_SHOWN)
    .map((pick) => `${pick.name} (${pick.position}, ${pick.pick})`)
  const more = future.length > FUTURE_SHOWN ? `, +${future.length - FUTURE_SHOWN} more` : ''
  return `Simulated with your later picks: ${shown.join(', ')}${more}`
}

function recentReason({ recent }: PlayerSim): string | null {
  if (!recent) return null
  const games = `Last ${recent.games} ${recent.games === 1 ? 'game' : 'games'}`
  const share = recent.share === null ? '' : `, ${percent(recent.share)} of ${recent.share_of}`
  const usage = Math.round((recent.usage - 1) * 100) === 0 ? '' : ` (usage ${change(recent.usage)})`
  return `${games}: ${recent.mean.toFixed(1)} pts/game${share}${usage}`
}

function matchupReason({ best_matchup, worst_matchup }: PlayerSim): string | null {
  if (!best_matchup) return null
  const named = [`${best_matchup.opponent} ${change(best_matchup.factor)}`]
  if (worst_matchup) named.push(`${worst_matchup.opponent} ${change(worst_matchup.factor)}`)
  return `Likely matchups vs an average team: ${named.join(', ')}`
}

function change(factor: number): string {
  const points = Math.round((factor - 1) * 100)
  return points < 0 ? `−${-points}%` : `+${points}%`
}

function availabilitySource(picks: number): string {
  return picks > 0
    ? `Odds of being there at your next pick come from how far ${picks.toLocaleString()} picks in your finished drafts landed from ADP.`
    : 'Odds of being there at your next pick use a default spread around ADP until more of your drafts finish.'
}

function pointsSource(statsThroughWeek: number | null): string {
  return statsThroughWeek
    ? `Sleeper stats through week ${statsThroughWeek}, blended with ADP`
    : 'ADP alone (Sleeper stats unavailable)'
}

function pickNumber(text: string): number | undefined {
  const number = Number.parseInt(text, 10)
  return Number.isInteger(number) && number > 0 ? number : undefined
}

function slotFor(position: string, needs: readonly string[]): string {
  if (position === 'QB') return 'QB'
  if (needs.includes(position)) return position
  if (FLEX_POSITIONS.includes(position) && needs.includes('FLX')) return 'FLX'
  return '–'
}

function matches(position: string, filter: string): boolean {
  if (filter === 'All' || position === filter) return true
  return filter === RECEIVER && (position === 'WR' || position === 'TE')
}

function suggestionKey(suggestion: Suggestion): string {
  return `${suggestion.name}-${suggestion.nfl_team}`
}

interface DraftHelperProps {
  excluded: readonly string[]
  byes?: readonly string[]
  adjustments?: Readonly<Record<string, number>>
  limits?: PlatformLimits
  onRoster?: (roster: RosterGrid) => void
}

const IGNORE = () => {}

type SortKey = 'score' | 'adp' | 'trend' | 'lineup' | 'points' | 'pod' | 'own' | 'field' | 'mine'

interface Sort {
  key: SortKey
  descending: boolean
}

const DEFAULT_SORT: Sort = { key: 'score', descending: true }

function sortValue(suggestion: Suggestion, key: SortKey): number | null {
  switch (key) {
    case 'score':
      return suggestion.score
    case 'adp':
      return suggestion.adp
    case 'trend':
      return suggestion.adp_trend?.rise ?? null
    case 'lineup':
      return suggestion.simulation?.counted ?? null
    case 'points':
      return suggestion.simulation?.points ?? null
    case 'pod':
      return suggestion.simulation?.pod_win ?? null
    case 'own':
      return suggestion.ownership
    case 'field':
      return suggestion.field_ownership
    case 'mine':
      return suggestion.exposure
  }
}

function sortSuggestions(suggestions: readonly Suggestion[], { key, descending }: Sort) {
  if (key === DEFAULT_SORT.key && descending) return [...suggestions]
  return [...suggestions].sort((one, other) => {
    const a = sortValue(one, key)
    const b = sortValue(other, key)
    if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1
    return descending ? b - a : a - b
  })
}

function DraftHelper({
  excluded,
  byes = [],
  adjustments = {},
  limits = DEFAULT_LIMITS,
  onRoster = IGNORE,
}: DraftHelperProps) {
  const [draft, setDraft] = useState<Draft>(loadDraft)
  const [result, setResult] = useState<Result>({ status: 'idle' })
  const [sort, setSort] = useState<Sort>(DEFAULT_SORT)
  const lastPodWin = useRef<{ picks: string[]; win: number } | null>(null)
  const [position, setPosition] = useState('All')
  const [open, setOpen] = useState<string | null>(null)

  function update(change: Partial<Draft>) {
    const next = { ...draft, ...change }
    setDraft(next)
    saveDraft(next)
  }

  async function runSuggestions(current: Draft) {
    setResult({ status: 'loading' })
    const picks = lines(current.picks)
    const last = lastPodWin.current
    const podWin =
      last !== null && picks.length > 0 && last.picks.every((name) => picks.includes(name))
        ? last.win
        : null
    try {
      const data = await fetchSuggestions({
        platform: current.platform,
        picks,
        taken: lines(current.taken),
        exclude: [...excluded],
        byes: [...byes],
        value_weight: current.valueWeight,
        odds_weight: current.oddsWeight,
        adjustments: { ...adjustments },
        later_pick: pickNumber(current.laterPick),
        position_limits: limits[current.platform],
        simulation_weight: current.simulationWeight,
        pod_weight: current.podWeight,
        ceiling_weight: current.ceilingWeight,
        returning: lines(current.returning),
        complete_bonus: current.bonuses.completeBonus,
        ideal_bonus: current.bonuses.idealBonus,
        wild_card_bonus: current.bonuses.wildCardBonus,
        can_wait_factor: current.bonuses.canWaitFactor,
        bye_over_cap_factor: current.bonuses.byeOverCapFactor,
        teammate_factor: current.bonuses.teammateFactor,
        new_team_factor: current.bonuses.newTeamFactor,
        overlap_factor: current.bonuses.overlapFactor,
        clash_factor: current.bonuses.clashFactor,
        second_bye_factor: current.bonuses.secondByeFactor,
        trend_weight: current.bonuses.trendWeight,
        ...(current.fromDraftKings && current.contestKey
          ? { contest_key: current.contestKey }
          : {}),
        ...((current.fromDraftKings || current.fromBoard) && current.upcomingPicks.length > 0
          ? { upcoming_picks: current.upcomingPicks }
          : {}),
        ...(current.fromBoard && current.board.length > 0
          ? { board: current.board, pod_size: current.podSize, advancing: current.advancing }
          : {}),
        ...(podWin !== null ? { pod_win: podWin } : {}),
      })
      lastPodWin.current = data.pod_win != null ? { picks, win: data.pod_win } : null
      setResult({ status: 'loaded', data })
      setOpen(null)
      onRoster(data.roster)
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Something went wrong'
      setResult({ status: 'error', message })
    }
  }

  function suggest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void runSuggestions(draft)
  }

  function loadFromDraftKings({ contest_key, draft: live }: LiveDraftResponse) {
    const names = (mine: boolean) =>
      live.picks
        .filter((pick) => pick.mine === mine)
        .map((pick) => pick.name)
        .join('\n')
    const later = live.my_upcoming_picks[1]
    const next: Draft = {
      ...draft,
      platform: 'DraftKings',
      picks: names(true),
      taken: names(false),
      fromDraftKings: true,
      fromBoard: false,
      board: [],
      contestKey: contest_key,
      upcomingPicks: live.my_upcoming_picks.slice(1),
      laterPick: later === undefined ? '' : String(later),
    }
    setDraft(next)
    saveDraft(next)
    void runSuggestions(next)
  }

  function loadFromBoard(board: BoardResponse, { advancing }: BoardSettings) {
    const names = (mine: boolean) =>
      board.picks
        .filter((pick) => pick.mine === mine)
        .map((pick) => pick.name)
        .join('\n')
    const upcoming = board.my_upcoming_picks
    const onTheClock = upcoming[0] === board.next_pick
    const later = onTheClock ? upcoming.slice(1) : upcoming
    const next: Draft = {
      ...draft,
      platform: 'Underdog',
      picks: names(true),
      taken: names(false),
      fromDraftKings: false,
      fromBoard: true,
      board: board.picks.map(({ overall, name, mine }) => ({ overall, name, mine })),
      podSize: board.teams,
      advancing,
      contestKey: '',
      upcomingPicks: later,
      laterPick: later[0] === undefined ? '' : String(later[0]),
    }
    setDraft(next)
    saveDraft(next)
    const finished = upcoming.length === 0 && board.picks.some((pick) => pick.mine)
    if (finished) {
      setResult({ status: 'finished' })
      return
    }
    void runSuggestions(next)
  }

  function reasons(suggestion: Suggestion): string[] {
    const matchups = suggestion.simulation ? matchupReason(suggestion.simulation) : null
    const recent = suggestion.simulation ? recentReason(suggestion.simulation) : null
    const future = suggestion.simulation ? futureReason(suggestion.simulation) : null
    const trend = trendReason(suggestion)
    const stack = stackReason(suggestion)
    const team = teamReason(suggestion)
    const otherDrafts = result.status === 'loaded' ? (result.data.other_drafts ?? 0) : 0
    const overlap = overlapReason(suggestion, otherDrafts, draft.bonuses.overlapFactor)
    const opponents = result.status === 'loaded' ? (result.data.pod_opponents ?? 0) : 0
    const pod = suggestion.simulation
      ? podReason(suggestion.simulation, opponents, advancingNow)
      : null
    const ceiling = suggestion.simulation ? ceilingReason(suggestion.simulation) : null
    return [
      ...(suggestion.capped ? [suggestion.capped] : []),
      ...(stack ? [stack] : []),
      ...(team ? [team] : []),
      ...(overlap ? [overlap] : []),
      ...clashReasons(suggestion),
      ...secondByeReasons(suggestion),
      ...(trend ? [trend] : []),
      ...(suggestion.simulation ? [simulationReason(suggestion.simulation)] : []),
      ...(pod ? [pod] : []),
      ...(ceiling ? [ceiling] : []),
      ...(recent ? [recent] : []),
      ...(matchups ? [matchups] : []),
      ...(future ? [future] : []),
      ...(byes.length > 0 && suggestion.wild_card_gain > 0
        ? [wildCardReason(suggestion.wild_card_gain)]
        : []),
      ...suggestion.impacts.slice(0, REASONS_SHOWN).map(reason),
    ]
  }

  const filter = FILTERS[draft.platform].includes(position) ? position : 'All'
  const filtered =
    result.status === 'loaded'
      ? result.data.suggestions.filter((suggestion) => matches(suggestion.position, filter))
      : []
  const top = filtered.find((suggestion) => suggestion.capped === null) ?? filtered[0]
  const explained = new Set(
    filtered.filter((suggestion) => suggestion.capped === null).slice(0, TOP_REASONS),
  )
  const shown = sortSuggestions(filtered, sort)

  function sortBy(key: SortKey) {
    setSort((current) =>
      current.key === key
        ? { key, descending: !current.descending }
        : { key, descending: key !== 'adp' },
    )
  }

  function header(key: SortKey, label: ReactNode) {
    const active = sort.key === key
    return (
      <th scope="col" aria-sort={active ? (sort.descending ? 'descending' : 'ascending') : 'none'}>
        <button type="button" className="suggestion-sort" onClick={() => sortBy(key)}>
          {label}
          {active && (sort.descending ? ' ▼' : ' ▲')}
        </button>
      </th>
    )
  }
  const simulated = result.status === 'loaded' && result.data.simulation_runs !== null
  const podded = simulated && (result.data.pod_opponents ?? 0) > 0
  const columns = 8 + (simulated ? 2 : 0) + (podded ? 1 : 0)
  const advancingNow = draft.fromBoard ? draft.advancing : 1

  return (
    <section className="draft-helper" aria-labelledby="draft-helper-heading">
      <h3 id="draft-helper-heading" className="visually-hidden">
        Draft helper
      </h3>
      <div className="draft-layout">
        <div className="draft-side">
          <LiveDraftPicker onLoad={loadFromDraftKings} />
          <BoardPaste onLoad={loadFromBoard} />
          {draft.fromBoard && (
            <p className="draft-helper-source">
              Picks filled from the Underdog board.{' '}
              <button
                type="button"
                className="button-link"
                onClick={() => update({ fromBoard: false, board: [] })}
              >
                Edit by hand
              </button>
            </p>
          )}
          {draft.fromDraftKings && (
            <p className="draft-helper-source">
              Picks filled from DraftKings.{' '}
              <button
                type="button"
                className="button-link"
                onClick={() => update({ fromDraftKings: false })}
              >
                Edit by hand
              </button>
            </p>
          )}
          <form id={FORM_ID} className="draft-helper-form" onSubmit={suggest}>
            <details
              className="draft-helper-section"
              open={!draft.fromDraftKings && !draft.fromBoard}
            >
              <summary>Picks</summary>
              <label>
                Site
                <select
                  disabled={draft.fromDraftKings || draft.fromBoard}
                  value={draft.platform}
                  onChange={(event) => update({ platform: event.target.value as Platform })}
                >
                  <option value="DraftKings">DraftKings</option>
                  <option value="Underdog">Underdog</option>
                </select>
              </label>
              <label>
                My picks (one per line)
                <textarea
                  rows={6}
                  readOnly={draft.fromDraftKings || draft.fromBoard}
                  value={draft.picks}
                  onChange={(event) => update({ picks: event.target.value })}
                />
              </label>
              <label>
                Taken by others (optional)
                <textarea
                  rows={4}
                  readOnly={draft.fromDraftKings || draft.fromBoard}
                  value={draft.taken}
                  onChange={(event) => update({ taken: event.target.value })}
                />
              </label>
              <label>
                My pick after this one (optional)
                <input
                  type="number"
                  min={1}
                  inputMode="numeric"
                  value={draft.laterPick}
                  onChange={(event) => update({ laterPick: event.target.value })}
                />
              </label>
            </details>
            <details className="draft-helper-section">
              <summary>Injuries</summary>
              <p className="playoff-muted">
                The simulation counts players on IR or PUP as out for the playoffs.
              </p>
              <label>
                Back for the playoffs (one per line)
                <textarea
                  rows={3}
                  value={draft.returning}
                  onChange={(event) => update({ returning: event.target.value })}
                />
              </label>
            </details>
            <details className="draft-helper-section">
              <summary>Weighting</summary>
              <label>
                Stack or value
                <input
                  type="range"
                  min={0}
                  max={MAX_VALUE_WEIGHT}
                  step={0.25}
                  value={draft.valueWeight}
                  onChange={(event) => update({ valueWeight: Number(event.target.value) })}
                />
                <span className="range-ends">
                  <span>more stacking</span>
                  <span>best player</span>
                </span>
              </label>
              <label>
                Super Bowl matchup odds
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.25}
                  value={draft.oddsWeight}
                  onChange={(event) => update({ oddsWeight: Number(event.target.value) })}
                />
                <span className="range-ends">
                  <span>ignore</span>
                  <span>lean on them</span>
                </span>
              </label>
              <label>
                Simulated playoff lineups
                <input
                  type="range"
                  min={0}
                  max={MAX_SIMULATION_WEIGHT}
                  step={0.25}
                  value={draft.simulationWeight}
                  onChange={(event) => update({ simulationWeight: Number(event.target.value) })}
                />
                <span className="range-ends">
                  <span>off</span>
                  <span>lean on them</span>
                </span>
              </label>
              <label>
                Winning your pod (Wild Card week)
                <input
                  type="range"
                  min={0}
                  max={MAX_POD_WEIGHT}
                  step={0.25}
                  value={draft.podWeight}
                  onChange={(event) => update({ podWeight: Number(event.target.value) })}
                />
                <span className="range-ends">
                  <span>ignore</span>
                  <span>lean on it</span>
                </span>
              </label>
              <label>
                Spike weeks (your best 10% of playoffs)
                <input
                  type="range"
                  min={0}
                  max={MAX_CEILING_WEIGHT}
                  step={0.25}
                  value={draft.ceilingWeight}
                  onChange={(event) => update({ ceilingWeight: Number(event.target.value) })}
                />
                <span className="range-ends">
                  <span>ignore</span>
                  <span>lean on them</span>
                </span>
              </label>
              <p className="weighting-subheading">Bonuses and discounts</p>
              {BONUS_SLIDERS.map(({ key, label, max, step, factor }) => (
                <label key={key}>
                  <span className="weighting-label">
                    <span>{label}</span>
                    <span className="weighting-value">{bonusText(draft.bonuses[key], factor)}</span>
                  </span>
                  <input
                    type="range"
                    min={0}
                    max={max}
                    step={step}
                    value={draft.bonuses[key]}
                    onChange={(event) =>
                      update({ bonuses: { ...draft.bonuses, [key]: Number(event.target.value) } })
                    }
                  />
                </label>
              ))}
              <button type="button" onClick={() => update(DEFAULT_WEIGHTS)}>
                Reset weights
              </button>
            </details>
          </form>
        </div>

        <section className="draft-suggestions" aria-labelledby="suggestions-heading">
          {result.status === 'loaded' && <MyTeam roster={result.data.roster} />}
          <div className="draft-suggestions-header">
            <h3 id="suggestions-heading">
              Suggested picks <a href="#combo-grid-heading">combo grid ↓</a>
            </h3>
            <div className="draft-suggestions-actions">
              <div className="segmented" role="group" aria-label="Position">
                {FILTERS[draft.platform].map((name) => (
                  <button
                    key={name}
                    type="button"
                    aria-pressed={filter === name}
                    onClick={() => setPosition(name)}
                  >
                    {name}
                  </button>
                ))}
              </div>
              <button
                type="submit"
                form={FORM_ID}
                className="button-primary"
                disabled={result.status === 'loading'}
              >
                Suggest picks
              </button>
            </div>
          </div>

          {result.status === 'idle' && (
            <p className="playoff-muted">
              Load a DraftKings draft, or type your picks under Picks, then Suggest picks.
            </p>
          )}
          {result.status === 'finished' && (
            <p className="playoff-muted">
              All your picks are in on this board, so there’s nothing to suggest.
            </p>
          )}
          {result.status === 'error' && <p role="alert">{result.message}</p>}
          {result.status === 'loaded' && (
            <>
              {result.data.unknown.length > 0 && (
                <p className="draft-helper-unknown">
                  {`Not on the ADP tab: ${result.data.unknown.join(', ')}`}
                </p>
              )}
              {result.data.pod_win != null && (
                <p className="draft-helper-pod">
                  {`Your pod ${podChance(advancingNow)} now: ${(result.data.pod_win * 100).toFixed(1)}%, with your later picks as simulated (an even share is ${((100 * advancingNow) / ((result.data.pod_opponents ?? 0) + 1)).toFixed(1)}%)`}
                </p>
              )}
              {(result.data.other_drafts ?? 0) > 0 && result.data.super_bowl_exposure && (
                <p className="playoff-muted draft-helper-exposure">
                  {exposureLine(result.data.super_bowl_exposure, result.data.other_drafts ?? 0)}
                </p>
              )}
              {byes.length > 0 && (
                <p className="draft-helper-wild-card">
                  {`Wild Card lineup: ${result.data.wild_card.filled}/${result.data.wild_card.slots} filled · ${players(result.data.wild_card.bye_players)} on bye teams`}
                </p>
              )}
              {byes.length > 0 &&
                result.data.wild_card.bye_players > result.data.wild_card.bye_cap && (
                  <p role="alert" className="draft-helper-warning">
                    {`${players(result.data.wild_card.bye_players)} on bye teams (cap ${result.data.wild_card.bye_cap}): make sure you can fill a Wild Card lineup`}
                  </p>
                )}
              <div className="combo-grid-scroll suggestions-scroll">
                <table className="suggestions" aria-label="Suggested picks">
                  <thead>
                    <tr>
                      <th scope="col">Player</th>
                      <th scope="col">Slot</th>
                      {header('adp', 'ADP')}
                      {header(
                        'trend',
                        <abbr title="Picks his ADP moved over the last two weeks: ▲ going earlier, ▼ going later">
                          Trend
                        </abbr>,
                      )}
                      {header('score', 'Score')}
                      {simulated && (
                        <>
                          {header(
                            'lineup',
                            <abbr title="Share of playoff weeks he'd be in your lineup">
                              Lineup
                            </abbr>,
                          )}
                          {header(
                            'points',
                            <abbr title="Best-ball points he'd add over the playoffs">+Pts</abbr>,
                          )}
                        </>
                      )}
                      {podded &&
                        header(
                          'pod',
                          <abbr
                            title={
                              advancingNow > 1
                                ? `Chance your finished roster finishes top ${advancingNow} in your pod in Wild Card week`
                                : 'Chance your finished roster wins your pod in Wild Card week'
                            }
                          >
                            Pod
                          </abbr>,
                        )}
                      {header('own', 'DK own')}
                      {header('field', 'Field')}
                      {header('mine', 'Mine')}
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((suggestion) => {
                      const key = suggestionKey(suggestion)
                      const isOpen = open === null ? suggestion === top : open === key
                      const summary = explained.has(suggestion)
                        ? topReason(suggestion, result.data.suggestions, {
                            laterPick: draft.laterPick,
                            advancing: advancingNow,
                          })
                        : null
                      const rowClass = [
                        suggestion === top && 'suggestion-top',
                        suggestion.capped && 'suggestion-capped',
                      ]
                        .filter(Boolean)
                        .join(' ')
                      return (
                        <Fragment key={key}>
                          <tr className={rowClass || undefined}>
                            <th scope="row">
                              <button
                                type="button"
                                className="suggestion-name"
                                aria-expanded={isOpen}
                                onClick={() => setOpen(isOpen ? '' : key)}
                              >
                                {suggestion.name}
                              </button>
                              <span className="playoff-muted">
                                {` ${suggestion.position}, ${suggestion.nfl_team}`}
                              </span>
                              {byes.length > 0 && suggestion.on_bye && (
                                <span className="suggestion-bye">bye</span>
                              )}
                              {suggestion.capped && (
                                <span className="suggestion-capped-tag">{suggestion.capped}</span>
                              )}
                              {suggestion.availability != null && (
                                <span className="suggestion-wait">
                                  {`${percent(suggestion.availability)} there at pick ${draft.laterPick}`}
                                </span>
                              )}
                            </th>
                            <td>{slotFor(suggestion.position, result.data.roster.needs)}</td>
                            <td>{suggestion.adp?.toFixed(1) ?? '–'}</td>
                            <td className="suggestion-trend">
                              {suggestion.adp_trend ? trendText(suggestion.adp_trend) : '–'}
                            </td>
                            <td className="suggestion-score">{suggestion.score.toFixed(2)}</td>
                            {simulated && (
                              <>
                                <td>
                                  {suggestion.simulation
                                    ? percent(suggestion.simulation.counted)
                                    : '–'}
                                </td>
                                <td>{suggestion.simulation?.points.toFixed(1) ?? '–'}</td>
                              </>
                            )}
                            {podded && (
                              <td>
                                {suggestion.simulation?.pod_win != null
                                  ? percent(suggestion.simulation.pod_win)
                                  : '–'}
                              </td>
                            )}
                            <td>
                              {suggestion.ownership === null
                                ? '–'
                                : `${suggestion.ownership.toFixed(1)}%`}
                            </td>
                            <td>
                              {suggestion.field_ownership === null
                                ? '–'
                                : percent(suggestion.field_ownership)}
                            </td>
                            <td>{percent(suggestion.exposure)}</td>
                          </tr>
                          {summary && (
                            <tr className="suggestion-summary">
                              <td colSpan={columns}>
                                <div>{summary}</div>
                              </td>
                            </tr>
                          )}
                          {isOpen && (
                            <tr className="suggestion-why">
                              <td colSpan={columns}>{reasons(suggestion).join('; ')}</td>
                            </tr>
                          )}
                        </Fragment>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              <p className="playoff-muted suggestion-notes">
                {[
                  'Click a player to see which combos he gets you closer to.',
                  shown.some((suggestion) => suggestion.capped)
                    ? 'Greyed players are over a position limit (Season setup) but still available.'
                    : null,
                  draft.oddsWeight > 0
                    ? result.data.super_bowl_odds_fetched_at
                      ? `Combos weighted by Super Bowl odds from ESPN at ${ownershipTime(result.data.super_bowl_odds_fetched_at)}.`
                      : 'Super Bowl odds unavailable, so combos are not weighted.'
                    : null,
                  draft.simulationWeight > 0
                    ? result.data.simulation_runs !== null
                      ? `Lineup and +Pts come from ${result.data.simulation_runs.toLocaleString()} simulated playoffs, with points per game from ${pointsSource(result.data.stats_through_week)}.`
                      : 'Playoff odds unavailable, so lineups were not simulated.'
                    : null,
                  podded
                    ? `Pod is how often your finished roster ${advancingNow > 1 ? `finishes in the top ${advancingNow} of` : 'outscores the other'} ${advancingNow > 1 ? `the ${(result.data.pod_opponents ?? 0) + 1}` : result.data.pod_opponents} rosters in your draft in Wild Card week, their remaining picks filled by ADP; bye-team players score nothing that week.`
                    : null,
                  shown.some((suggestion) => suggestion.availability != null)
                    ? availabilitySource(result.data.availability_picks)
                    : null,
                  result.data.ownership_fetched_at
                    ? `DK own % from the draft loaded at ${ownershipTime(result.data.ownership_fetched_at)}.`
                    : 'Load a DraftKings draft to see DK own %.',
                  result.data.field_drafts > 0
                    ? `Field % is how often each player went in the ${drafts(result.data.field_drafts)} you loaded.`
                    : 'Field % fills in once a draft you loaded has finished.',
                ]
                  .filter((line) => line !== null)
                  .map((line) => (
                    <span key={line}>{line} </span>
                  ))}
              </p>
            </>
          )}
        </section>
      </div>
    </section>
  )
}

export default DraftHelper
