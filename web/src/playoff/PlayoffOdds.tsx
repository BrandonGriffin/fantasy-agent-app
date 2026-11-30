import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, fetchPlayoffOdds, refreshPlayoffOdds } from './api'
import { AFC, NFC } from './teams'
import type { PlayoffOdds as Odds, TeamOdds } from './types'

const MAX_ADJUSTMENT = 14
const CUTOFFS_KEY = 'playoff-odds-cutoffs'

export type Adjustments = Readonly<Record<string, number>>

export interface OddsToggles {
  excluded: string[]
  byes: string[]
}

interface Cutoffs {
  missBelow: number
  byeAbove: number
}

const DEFAULT_CUTOFFS: Cutoffs = { missBelow: 15, byeAbove: 50 }

function isPercent(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100
}

function loadCutoffs(): Cutoffs {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(CUTOFFS_KEY) ?? '{}')
    if (typeof saved !== 'object' || saved === null) return DEFAULT_CUTOFFS
    const { missBelow, byeAbove } = saved as Record<string, unknown>
    return {
      missBelow: isPercent(missBelow) ? missBelow : DEFAULT_CUTOFFS.missBelow,
      byeAbove: isPercent(byeAbove) ? byeAbove : DEFAULT_CUTOFFS.byeAbove,
    }
  } catch {
    return DEFAULT_CUTOFFS
  }
}

function saveCutoffs(cutoffs: Cutoffs) {
  try {
    localStorage.setItem(CUTOFFS_KEY, JSON.stringify(cutoffs))
  } catch {
    // Storage can be unavailable (private windows); the cutoffs just won't be remembered.
  }
}

function missesPlayoffs(team: TeamOdds, cutoffs: Cutoffs): boolean {
  return team.playoffs < cutoffs.missBelow / 100
}

function getsBye(team: TeamOdds, cutoffs: Cutoffs): boolean {
  return team.bye > cutoffs.byeAbove / 100
}

type Load =
  { status: 'loading' } | { status: 'loaded'; data: Odds } | { status: 'error'; message: string }

function toggles(odds: Odds, cutoffs: Cutoffs): OddsToggles {
  const teams = (keep: (team: TeamOdds) => boolean) =>
    odds.teams
      .filter(keep)
      .map((team) => team.team)
      .sort()
  return {
    excluded: teams((team) => missesPlayoffs(team, cutoffs)),
    byes: teams((team) => getsBye(team, cutoffs)),
  }
}

function percent(share: number): string {
  if (share > 0 && share < 0.005) return '<1%'
  if (share < 1 && share > 0.995) return '>99%'
  return `${Math.round(share * 100)}%`
}

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong loading playoff odds'
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
}

function keyOf(adjustments: Adjustments): string {
  return JSON.stringify(
    Object.entries(adjustments).sort(([one], [other]) => one.localeCompare(other)),
  )
}

function signed(points: number): string {
  return points > 0 ? `+${points}` : String(points)
}

function without(adjustments: Adjustments, team: string): Adjustments {
  return Object.fromEntries(Object.entries(adjustments).filter(([name]) => name !== team))
}

export type TeamStatus = 'in' | 'bye' | 'out'

const STATUSES: ReadonlyArray<readonly [TeamStatus, string]> = [
  ['in', 'In'],
  ['bye', 'Bye'],
  ['out', 'Out'],
]

interface TeamRow {
  team: string
  odds: TeamOdds | null
}

function strongestFirst(teams: readonly string[], odds: Odds | null): TeamRow[] {
  const found = new Map((odds?.teams ?? []).map((team) => [team.team, team]))
  return teams
    .map((team) => ({ team, odds: found.get(team) ?? null }))
    .sort(
      (one, other) =>
        (other.odds?.super_bowl ?? 0) - (one.odds?.super_bowl ?? 0) ||
        (other.odds?.playoffs ?? 0) - (one.odds?.playoffs ?? 0),
    )
}

function rowClass(status: TeamStatus): string | undefined {
  if (status === 'out') return 'odds-out'
  if (status === 'bye') return 'odds-bye'
  return undefined
}

interface OddsTableProps {
  conference: string
  rows: TeamRow[]
  statusOf: (team: string) => TeamStatus
  onStatus: (team: string, status: TeamStatus) => void
}

function OddsTable({ conference, rows, statusOf, onStatus }: OddsTableProps) {
  const count = (status: TeamStatus) => rows.filter((row) => statusOf(row.team) === status).length
  const shown = (share: number | undefined) => (share === undefined ? '–' : percent(share))

  return (
    <table className="odds-table" aria-label={`${conference} playoff odds`}>
      <caption>
        {conference}{' '}
        <span className="playoff-muted">{`${count('in')} in, ${count('bye')} bye, ${count('out')} out`}</span>
      </caption>
      <thead>
        <tr>
          <th scope="col">Team</th>
          <th scope="col">Playoffs</th>
          <th scope="col">Bye</th>
          <th scope="col">Super Bowl</th>
          <th scope="col">Adj</th>
          <th scope="col">Status</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ team, odds }) => {
          const status = statusOf(team)
          return (
            <tr key={team} className={rowClass(status)}>
              <th scope="row">{team}</th>
              <td>{shown(odds?.playoffs)}</td>
              <td>{shown(odds?.bye)}</td>
              <td>{shown(odds?.super_bowl)}</td>
              <td className="odds-adjustment">
                {odds && odds.adjustment !== 0 ? signed(odds.adjustment) : ''}
              </td>
              <td>
                <div className="team-status" role="group" aria-label={`${team} status`}>
                  {STATUSES.map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      className={`team-status-${value}`}
                      aria-pressed={status === value}
                      onClick={() => onStatus(team, value)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

interface CutoffInputProps {
  label: string
  value: number
  onChange: (value: number) => void
}

function CutoffInput({ label, value, onChange }: CutoffInputProps) {
  const [draft, setDraft] = useState(String(value))

  return (
    <label>
      {label}
      <input
        type="number"
        min={0}
        max={100}
        step={1}
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value)
          const next = Number(event.target.value)
          if (event.target.value.trim() !== '' && isPercent(next)) onChange(next)
        }}
      />
    </label>
  )
}

interface AdjustmentsEditorProps {
  adjustments: Adjustments
  onAdjust: (adjustments: Adjustments) => void
}

function AdjustmentsEditor({ adjustments, onAdjust }: AdjustmentsEditorProps) {
  const [team, setTeam] = useState<string>(AFC[0])
  const [points, setPoints] = useState('')

  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = Number(points)
    if (points.trim() === '' || !Number.isFinite(value) || Math.abs(value) > MAX_ADJUSTMENT) return
    const others = without(adjustments, team)
    onAdjust(value === 0 ? others : { ...others, [team]: value })
    setPoints('')
  }

  return (
    <fieldset className="odds-adjustments">
      <legend>Rating adjustments</legend>
      <p className="playoff-odds-rule">
        Points added to a team's rating and Vegas lines, e.g. -3 for an injured QB. They change
        these odds, Use odds and the combo weighting.
      </p>
      <form onSubmit={add}>
        <label>
          Team
          <select value={team} onChange={(event) => setTeam(event.target.value)}>
            {[...AFC, ...NFC].map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Points
          <input
            type="number"
            min={-MAX_ADJUSTMENT}
            max={MAX_ADJUSTMENT}
            step={0.5}
            value={points}
            onChange={(event) => setPoints(event.target.value)}
          />
        </label>
        <button type="submit">Adjust</button>
      </form>
      <div className="odds-adjustment-list">
        {Object.entries(adjustments)
          .sort(([one], [other]) => one.localeCompare(other))
          .map(([name, value]) => (
            <button
              key={name}
              type="button"
              aria-label={`Remove ${name} adjustment`}
              onClick={() => onAdjust(without(adjustments, name))}
            >
              {`${name} ${signed(value)} ×`}
            </button>
          ))}
      </div>
    </fieldset>
  )
}

interface PlayoffOddsProps {
  onUse: (toggles: OddsToggles) => void
  adjustments?: Adjustments
  onAdjust?: (adjustments: Adjustments) => void
  excluded?: readonly string[]
  byes?: readonly string[]
  onStatus?: (team: string, status: TeamStatus) => void
  onOdds?: (odds: Odds) => void
}

const NO_ADJUSTMENTS: Adjustments = {}
const NO_TEAMS: readonly string[] = []
const IGNORE = () => {}

function PlayoffOdds({
  onUse,
  adjustments = NO_ADJUSTMENTS,
  onAdjust = IGNORE,
  excluded = NO_TEAMS,
  byes = NO_TEAMS,
  onStatus = IGNORE,
  onOdds = IGNORE,
}: PlayoffOddsProps) {
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [refreshing, setRefreshing] = useState(false)
  const [cutoffs, setCutoffs] = useState<Cutoffs>(loadCutoffs)
  const adjustKey = JSON.stringify(adjustments)

  useEffect(() => {
    let ignore = false
    fetchPlayoffOdds(JSON.parse(adjustKey) as Adjustments).then(
      (data) => {
        if (ignore) return
        setLoad({ status: 'loaded', data })
        onOdds(data)
      },
      (error: unknown) => {
        if (!ignore) setLoad({ status: 'error', message: errorMessage(error) })
      },
    )
    return () => {
      ignore = true
    }
  }, [adjustKey, onOdds])

  async function refresh() {
    setRefreshing(true)
    try {
      const fresh = await refreshPlayoffOdds()
      const adjusted = Object.keys(adjustments).length > 0
      const data = adjusted ? await fetchPlayoffOdds(adjustments) : fresh
      setLoad({ status: 'loaded', data })
      onOdds(data)
    } catch (error) {
      setLoad({ status: 'error', message: errorMessage(error) })
    } finally {
      setRefreshing(false)
    }
  }

  function changeCutoffs(next: Cutoffs) {
    setCutoffs(next)
    saveCutoffs(next)
  }

  function statusOf(team: string): TeamStatus {
    if (excluded.includes(team)) return 'out'
    if (byes.includes(team)) return 'bye'
    return 'in'
  }

  const stale = load.status === 'loaded' && keyOf(load.data.adjustments) !== keyOf(adjustments)
  const odds = load.status === 'loaded' ? load.data : null

  return (
    <section className="playoff-odds" aria-labelledby="playoff-odds-heading">
      <h3 id="playoff-odds-heading">Playoff odds</h3>
      {odds && (
        <p className="playoff-muted">
          {`ESPN read at ${formatTime(odds.fetched_at)}, ${odds.games_left} games left, ${odds.runs.toLocaleString()} simulated seasons.`}
        </p>
      )}
      <div className="odds-cutoffs">
        <CutoffInput
          label="Out if playoff odds under %"
          value={cutoffs.missBelow}
          onChange={(missBelow) => changeCutoffs({ ...cutoffs, missBelow })}
        />
        <CutoffInput
          label="Bye if bye odds over %"
          value={cutoffs.byeAbove}
          onChange={(byeAbove) => changeCutoffs({ ...cutoffs, byeAbove })}
        />
        <button
          type="button"
          className="button-primary"
          disabled={load.status !== 'loaded' || stale}
          onClick={() => {
            if (load.status === 'loaded') onUse(toggles(load.data, cutoffs))
          }}
        >
          Use odds
        </button>
        <button type="button" onClick={refresh} disabled={refreshing}>
          Refresh odds
        </button>
      </div>
      <p className="playoff-muted">
        {`Use odds marks teams under ${cutoffs.missBelow}% to make the playoffs as out and teams over ${cutoffs.byeAbove}% to get the bye as byes. Change any team after with its In, Bye and Out buttons.`}
      </p>
      {load.status === 'loading' && <p>Loading playoff odds…</p>}
      {stale && <p>Re-simulating with your adjustments…</p>}
      {load.status === 'error' && <p role="alert">{load.message}</p>}
      <div className="playoff-odds-tables">
        <OddsTable
          conference="AFC"
          rows={strongestFirst(AFC, odds)}
          statusOf={statusOf}
          onStatus={onStatus}
        />
        <OddsTable
          conference="NFC"
          rows={strongestFirst(NFC, odds)}
          statusOf={statusOf}
          onStatus={onStatus}
        />
      </div>
      <AdjustmentsEditor adjustments={adjustments} onAdjust={onAdjust} />
    </section>
  )
}

export default PlayoffOdds
