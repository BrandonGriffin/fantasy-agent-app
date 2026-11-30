import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, fetchPlayoffOdds, refreshPlayoffOdds } from './api'
import { AFC, NFC } from './teams'
import type { PlayoffOdds as Odds, TeamOdds } from './types'

const EXCLUDE_BELOW = 0.15
const BYE_ABOVE = 0.5
const MAX_ADJUSTMENT = 14

export type Adjustments = Readonly<Record<string, number>>

export interface OddsToggles {
  excluded: string[]
  byes: string[]
}

type Load =
  { status: 'loading' } | { status: 'loaded'; data: Odds } | { status: 'error'; message: string }

function toggles(odds: Odds): OddsToggles {
  const teams = (keep: (team: TeamOdds) => boolean) =>
    odds.teams
      .filter(keep)
      .map((team) => team.team)
      .sort()
  return {
    excluded: teams((team) => team.playoffs < EXCLUDE_BELOW),
    byes: teams((team) => team.bye > BYE_ABOVE),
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

function rowClass(team: TeamOdds): string | undefined {
  if (team.playoffs < EXCLUDE_BELOW) return 'odds-out'
  if (team.bye > BYE_ABOVE) return 'odds-bye'
  return undefined
}

function OddsTable({ conference, teams }: { conference: string; teams: TeamOdds[] }) {
  return (
    <table className="odds-table" aria-label={`${conference} playoff odds`}>
      <thead>
        <tr>
          <th scope="col">Team</th>
          <th scope="col">Playoffs</th>
          <th scope="col">Division</th>
          <th scope="col">Bye</th>
          <th scope="col">Super Bowl</th>
          <th scope="col">Win</th>
        </tr>
      </thead>
      <tbody>
        {teams.map((team) => (
          <tr key={team.team} className={rowClass(team)}>
            <th scope="row">
              {team.team}
              {team.adjustment !== 0 && (
                <span className="odds-adjustment">{` ${signed(team.adjustment)}`}</span>
              )}
            </th>
            <td>{percent(team.playoffs)}</td>
            <td>{percent(team.division)}</td>
            <td>{percent(team.bye)}</td>
            <td>{percent(team.super_bowl)}</td>
            <td>{percent(team.champion)}</td>
          </tr>
        ))}
      </tbody>
    </table>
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
}

const NO_ADJUSTMENTS: Adjustments = {}

function PlayoffOdds({
  onUse,
  adjustments = NO_ADJUSTMENTS,
  onAdjust = () => {},
}: PlayoffOddsProps) {
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [refreshing, setRefreshing] = useState(false)
  const adjustKey = JSON.stringify(adjustments)

  useEffect(() => {
    let ignore = false
    fetchPlayoffOdds(JSON.parse(adjustKey) as Adjustments).then(
      (data) => {
        if (!ignore) setLoad({ status: 'loaded', data })
      },
      (error: unknown) => {
        if (!ignore) setLoad({ status: 'error', message: errorMessage(error) })
      },
    )
    return () => {
      ignore = true
    }
  }, [adjustKey])

  async function refresh() {
    setRefreshing(true)
    try {
      const fresh = await refreshPlayoffOdds()
      const adjusted = Object.keys(adjustments).length > 0
      setLoad({ status: 'loaded', data: adjusted ? await fetchPlayoffOdds(adjustments) : fresh })
    } catch (error) {
      setLoad({ status: 'error', message: errorMessage(error) })
    } finally {
      setRefreshing(false)
    }
  }

  const stale = load.status === 'loaded' && keyOf(load.data.adjustments) !== keyOf(adjustments)

  return (
    <section className="playoff-odds" aria-labelledby="playoff-odds-heading">
      <h3 id="playoff-odds-heading">Playoff odds</h3>
      <div className="playoff-toolbar">
        <button
          type="button"
          disabled={load.status !== 'loaded' || stale}
          onClick={() => {
            if (load.status === 'loaded') onUse(toggles(load.data))
          }}
        >
          Use odds
        </button>
        <button type="button" onClick={refresh} disabled={refreshing}>
          Refresh odds
        </button>
        {load.status === 'loaded' && (
          <span>
            {`ESPN read at ${formatTime(load.data.fetched_at)} · ${load.data.games_left} games left · ${load.data.runs.toLocaleString()} simulated seasons`}
          </span>
        )}
      </div>
      <p className="playoff-odds-rule">
        Use odds sets teams under 15% to make the playoffs as missing them, and teams over 50% to
        get the bye as bye teams. You can still change any toggle after.
      </p>
      <AdjustmentsEditor adjustments={adjustments} onAdjust={onAdjust} />
      {load.status === 'loading' && <p>Loading playoff odds…</p>}
      {stale && <p>Re-simulating with your adjustments…</p>}
      {load.status === 'error' && <p role="alert">{load.message}</p>}
      {load.status === 'loaded' && (
        <details className="playoff-odds-teams">
          <summary>Odds by team</summary>
          <div className="playoff-odds-tables">
            {(['AFC', 'NFC'] as const).map((conference) => (
              <OddsTable
                key={conference}
                conference={conference}
                teams={load.data.teams.filter((team) => team.conference === conference)}
              />
            ))}
          </div>
        </details>
      )}
    </section>
  )
}

export default PlayoffOdds
