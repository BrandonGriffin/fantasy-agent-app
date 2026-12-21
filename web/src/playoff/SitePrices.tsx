import { useEffect, useState } from 'react'
import { ApiError, fetchSitePrices } from './api'
import type { PlayerPrice, SitePrices as Prices, TeamPrice } from './types'

type Load =
  { status: 'loading' } | { status: 'loaded'; data: Prices } | { status: 'error'; message: string }

const SHOWN = 15
const POSITIONS = ['All', 'QB', 'RB', 'WR', 'TE'] as const
type Position = (typeof POSITIONS)[number]
const DK_PICKS = 72
const UD_PICKS = 60
const POD_SIZE = 6

function percent(share: number): string {
  return `${Math.round(share * 100)}%`
}

function edge(share: number): string {
  const points = share * 100
  if (Math.abs(points) < 0.05) return '0.0%'
  return `${points > 0 ? '+' : '−'}${Math.abs(points).toFixed(1)}%`
}

function round(adp: number): number {
  return Math.ceil(adp / POD_SIZE)
}

function cheaper(share: number): string {
  if (Math.abs(share) < 0.0005) return 'Even'
  return share > 0 ? 'UD' : 'DK'
}

function PlayerTable({ label, players }: { label: string; players: PlayerPrice[] }) {
  return (
    <table className="odds-table site-prices-table" aria-label={label}>
      <caption>{label}</caption>
      <thead>
        <tr>
          <th scope="col">Player</th>
          <th scope="col">DK ADP</th>
          <th scope="col">UD ADP</th>
          <th scope="col">Edge</th>
          <th scope="col">You DK / UD</th>
        </tr>
      </thead>
      <tbody>
        {players.map((player) => (
          <tr key={player.name}>
            <th scope="row">
              {player.name}
              <span className="playoff-muted">{` ${player.position} ${player.nfl_team}`}</span>
              {player.capped && <span className="playoff-muted"> · often undrafted</span>}
            </th>
            <td>{`${player.dk_adp.toFixed(1)} (R${round(player.dk_adp)})`}</td>
            <td>{`${player.ud_adp.toFixed(1)} (R${round(player.ud_adp)})`}</td>
            <td>{edge(player.edge)}</td>
            <td>{`${percent(player.dk_exposure)} / ${percent(player.ud_exposure)}`}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function TeamTable({ teams }: { teams: TeamPrice[] }) {
  return (
    <table className="odds-table site-prices-table" aria-label="Teams">
      <caption>Teams</caption>
      <thead>
        <tr>
          <th scope="col">Team</th>
          <th scope="col">Players</th>
          <th scope="col">Edge</th>
          <th scope="col">Cheaper on</th>
          <th scope="col">Yours per roster DK / UD</th>
        </tr>
      </thead>
      <tbody>
        {teams.map((team) => (
          <tr key={team.nfl_team}>
            <th scope="row">{team.nfl_team}</th>
            <td>{team.players}</td>
            <td>{edge(team.edge)}</td>
            <td>{cheaper(team.edge)}</td>
            <td>{`${team.dk_per_roster.toFixed(1)} / ${team.ud_per_roster.toFixed(1)}`}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function gapsNote(gaps: Record<string, number>): string {
  const listed = Object.entries(gaps)
    .map(([position, gap]) => `${position} ${edge(gap)}`)
    .join(', ')
  return `Typical gap by position, Underdog less DraftKings: ${listed}.`
}

export default function SitePrices() {
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [position, setPosition] = useState<Position>('All')
  const [showCapped, setShowCapped] = useState(false)

  useEffect(() => {
    let ignore = false
    fetchSitePrices().then(
      (data) => {
        if (!ignore) setLoad({ status: 'loaded', data })
      },
      (error: unknown) => {
        if (ignore) return
        const message = error instanceof ApiError ? error.message : 'Could not load prices'
        setLoad({ status: 'error', message })
      },
    )
    return () => {
      ignore = true
    }
  }, [])

  const players =
    load.status === 'loaded'
      ? load.data.players.filter(
          (player) =>
            (showCapped || !player.capped) && (position === 'All' || player.position === position),
        )
      : []
  const onUnderdog = players.filter((player) => player.edge > 0).slice(0, SHOWN)
  const onDraftKings = players
    .filter((player) => player.edge < 0)
    .reverse()
    .slice(0, SHOWN)

  return (
    <section className="site-prices" aria-labelledby="site-prices-heading">
      <h3 id="site-prices-heading">DraftKings vs Underdog prices</h3>
      {load.status === 'loading' && <p className="playoff-muted">Comparing ADPs…</p>}
      {load.status === 'error' && <p role="alert">{load.message}</p>}
      {load.status === 'loaded' && (
        <>
          <div className="site-prices-filters">
            <div role="group" aria-label="Position" className="segmented">
              {POSITIONS.map((option) => (
                <button
                  key={option}
                  type="button"
                  aria-pressed={position === option}
                  onClick={() => setPosition(option)}
                >
                  {option}
                </button>
              ))}
            </div>
            <label>
              <input
                type="checkbox"
                checked={showCapped}
                onChange={(event) => setShowCapped(event.target.checked)}
              />
              Show last-round ADPs
            </label>
          </div>
          <div className="site-prices-tables">
            <PlayerTable label="Cheaper on Underdog" players={onUnderdog} />
            <PlayerTable label="Cheaper on DraftKings" players={onDraftKings} />
            <TeamTable teams={load.data.teams} />
          </div>
          <p className="playoff-muted">
            {`Each ADP is read as its share of the draft (${DK_PICKS} picks on DraftKings, ${UD_PICKS} on Underdog), so 10% is about a round on Underdog. Edge is how much later a player goes on Underdog than his position does: scoring and roster rules move whole positions, so only what's left is a player's own mispricing. ${gapsNote(load.data.position_gaps)} A last-round ADP is left out by default: the player often isn't drafted at all, so his price isn't a fair comparison. A team's edge is the mean of its players'. Your exposure is across your ${load.data.dk_rosters} DraftKings and ${load.data.ud_rosters} Underdog rosters.`}
          </p>
        </>
      )}
    </section>
  )
}
