import { type FormEvent, useState } from 'react'
import { ApiError } from '../playoff/api'
import { importDrafters } from './api'
import { useRememberedOpen } from './rememberedOpen'
import { formatMoney, ordinal } from './stats'
import { orderedLabel } from './tournamentOrder'
import type { DraftersBoard } from './types'

interface Props {
  board: DraftersBoard | null
  failed: string | null
  onImported: () => void
}

function position(name: string): number {
  return orderedLabel(name)?.position ?? Number.POSITIVE_INFINITY
}

function label(name: string): string {
  return orderedLabel(name)?.label ?? name
}

function place(value: number | null, entrants: number | null): string {
  if (value === null) return '–'
  return entrants === null ? ordinal(value) : `${ordinal(value)} of ${entrants.toLocaleString()}`
}

const OPEN_KEY = 'leaderboards-drafters-open'

function DraftersSection({ board, failed, onImported }: Props) {
  const [open, toggle] = useRememberedOpen(OPEN_KEY)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setResult(null)
    try {
      const imported = await importDrafters(text)
      const skipped =
        imported.unrecognized > 0 ? `; ${imported.unrecognized} other responses skipped` : ''
      setResult(`Imported ${imported.teams} teams${skipped}.`)
      setText('')
      onImported()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong importing')
    } finally {
      setBusy(false)
    }
  }

  const tournaments = [...(board?.tournaments ?? [])].sort(
    (one, other) => position(one.name) - position(other.name) || one.name.localeCompare(other.name),
  )
  const teams = [...(board?.teams ?? [])].sort(
    (one, other) =>
      position(one.tournament) - position(other.tournament) ||
      one.tournament.localeCompare(other.tournament) ||
      (one.place ?? Number.POSITIVE_INFINITY) - (other.place ?? Number.POSITIVE_INFINITY),
  )

  return (
    <details className="lb-section lb-underdog" open={open} onToggle={toggle}>
      <summary>
        <h3 id="drafters-heading">Drafters</h3>
      </summary>
      <p className="playoff-muted">
        Paste the contests response bodies you copied from Drafters in your own browser (DevTools,
        Network, Response), one per tournament. A team in the paid places counts as advancing. The
        app never contacts Drafters.
      </p>
      <form className="lb-underdog-form" onSubmit={submit}>
        <label htmlFor="drafters-paste">Drafters responses</label>
        <textarea
          id="drafters-paste"
          rows={4}
          value={text}
          onChange={(event) => setText(event.target.value)}
          spellCheck={false}
        />
        <button type="submit" disabled={busy || text.trim() === ''}>
          {busy ? 'Importing…' : 'Import'}
        </button>
      </form>
      {result && <p role="status">{result}</p>}
      {error && <p role="alert">{error}</p>}
      {failed && <p role="alert">{failed}</p>}

      {board && tournaments.length > 0 && (
        <>
          {board.captured_at && (
            <p className="playoff-muted">
              {`Last import ${new Date(board.captured_at).toLocaleString()}`}
              {board.updated_at &&
                `, standings from ${new Date(board.updated_at).toLocaleString()}`}
              .
            </p>
          )}
          <div className="lb-scroll">
            <table className="lb-table" aria-label="Drafters by tournament">
              <thead>
                <tr>
                  <th scope="col">Tournament</th>
                  <th scope="col">Advancing</th>
                  <th scope="col">Teams</th>
                  <th scope="col">Best place</th>
                  <th scope="col">Payouts</th>
                </tr>
              </thead>
              <tbody>
                {tournaments.map((tournament) => (
                  <tr key={tournament.name}>
                    <th scope="row">{label(tournament.name)}</th>
                    <td>{tournament.advancing}</td>
                    <td>{tournament.entries}</td>
                    <td>{place(tournament.best_place, tournament.entrants)}</td>
                    <td>{formatMoney(tournament.payouts)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details className="lb-underdog-teams">
            <summary>{`Teams (${teams.length})`}</summary>
            <div className="lb-scroll">
              <table className="lb-table" aria-label="Drafters teams">
                <thead>
                  <tr>
                    <th scope="col">Tournament</th>
                    <th scope="col">Place</th>
                    <th scope="col">Points</th>
                    <th scope="col">Payout</th>
                  </tr>
                </thead>
                <tbody>
                  {teams.map((team) => (
                    <tr key={team.league_id} className={team.payout > 0 ? 'lb-mine' : undefined}>
                      <th scope="row">{label(team.tournament)}</th>
                      <td>{place(team.place, team.entrants)}</td>
                      <td>{team.points === null ? '–' : team.points.toFixed(2)}</td>
                      <td>{formatMoney(team.payout)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </details>
  )
}

export default DraftersSection
