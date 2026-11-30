import { useEffect, useState } from 'react'
import { ApiError, fetchPlayoffOdds, refreshPlayoffOdds } from './api'
import type { PlayoffOdds as Odds, TeamOdds } from './types'

const EXCLUDE_BELOW = 0.15
const BYE_ABOVE = 0.5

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
            <th scope="row">{team.team}</th>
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

interface PlayoffOddsProps {
  onUse: (toggles: OddsToggles) => void
}

function PlayoffOdds({ onUse }: PlayoffOddsProps) {
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [refreshing, setRefreshing] = useState(false)

  useEffect(() => {
    let ignore = false
    fetchPlayoffOdds().then(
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
  }, [])

  async function refresh() {
    setRefreshing(true)
    try {
      setLoad({ status: 'loaded', data: await refreshPlayoffOdds() })
    } catch (error) {
      setLoad({ status: 'error', message: errorMessage(error) })
    } finally {
      setRefreshing(false)
    }
  }

  return (
    <section className="playoff-odds" aria-labelledby="playoff-odds-heading">
      <h3 id="playoff-odds-heading">Playoff odds</h3>
      <div className="playoff-toolbar">
        <button
          type="button"
          disabled={load.status !== 'loaded'}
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
      {load.status === 'loading' && <p>Loading playoff odds…</p>}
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
