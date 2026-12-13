import { type FormEvent, useState } from 'react'
import { ApiError } from '../playoff/api'
import { importUnderdog } from './api'
import { advancingKnown, formatMoney, formatSigned, ordinal } from './stats'
import { orderedLabel } from './tournamentOrder'
import type { UnderdogBoard, UnderdogImport, UnderdogTournament } from './types'

interface Props {
  board: UnderdogBoard | null
  failed: string | null
  onImported: () => void
}

function position(name: string): number {
  return orderedLabel(name)?.position ?? Number.POSITIVE_INFINITY
}

function label(name: string): string {
  return orderedLabel(name)?.label ?? name
}

function byOrder(one: UnderdogTournament, other: UnderdogTournament): number {
  return position(one.name) - position(other.name) || one.name.localeCompare(other.name)
}

function importSummary(result: UnderdogImport): string {
  const parts = [
    `${result.tournaments} tournaments`,
    `${result.teams} teams`,
    `${result.pods} pods`,
  ].join(', ')
  const skipped = result.unrecognized > 0 ? `; ${result.unrecognized} other responses skipped` : ''
  return `Imported ${parts}${skipped}.`
}

function captured(tournament: UnderdogTournament): string {
  return tournament.entries === null
    ? `${tournament.captured}`
    : `${tournament.captured} of ${tournament.entries}`
}

function UnderdogSection({ board, failed, onImported }: Props) {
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
      setResult(importSummary(await importUnderdog(text)))
      setText('')
      onImported()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Something went wrong importing')
    } finally {
      setBusy(false)
    }
  }

  const tournaments = [...(board?.tournaments ?? [])].sort(byOrder)
  const teams = [...(board?.teams ?? [])].sort(
    (one, other) =>
      position(one.tournament) - position(other.tournament) ||
      one.tournament.localeCompare(other.tournament) ||
      (one.place ?? 99) - (other.place ?? 99),
  )
  const unknown = tournaments.filter((tournament) => !advancingKnown(tournament))
  const missing = tournaments.filter(
    (tournament) => tournament.entries !== null && tournament.captured < tournament.entries,
  )

  return (
    <section className="lb-section lb-underdog" aria-labelledby="underdog-heading">
      <h3 id="underdog-heading">Underdog</h3>
      <p className="playoff-muted">
        Paste response bodies you copied from Underdog in your own browser (DevTools, Network,
        Response): the slate’s tournament rounds, each tournament’s drafts pages, and any pods you
        opened. Several at once is fine. The app never contacts Underdog.
      </p>
      <form className="lb-underdog-form" onSubmit={submit}>
        <label htmlFor="underdog-paste">Underdog responses</label>
        <textarea
          id="underdog-paste"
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
            <p className="playoff-muted">{`Last import ${new Date(board.captured_at).toLocaleString()}.`}</p>
          )}
          {unknown.length > 0 && (
            <p className="playoff-muted">
              {`Advancing not known yet for ${unknown.map((tournament) => label(tournament.name)).join(', ')}: paste one drafts page from each that shows an advancing team. After that, the two slates alone keep these counts current.`}
            </p>
          )}
          {missing.length > 0 && (
            <p className="playoff-muted">
              {`Team list incomplete (only needed for places and gaps): ${missing.map((tournament) => `${label(tournament.name)} ${(tournament.entries ?? 0) - tournament.captured}`).join(', ')} missing.`}
            </p>
          )}
          <div className="lb-scroll">
            <table className="lb-table" aria-label="Underdog by tournament">
              <thead>
                <tr>
                  <th scope="col">Tournament</th>
                  <th scope="col">Advancing</th>
                  <th scope="col">Teams</th>
                  <th scope="col">Payouts</th>
                </tr>
              </thead>
              <tbody>
                {tournaments.map((tournament) => (
                  <tr key={tournament.name}>
                    <th scope="row">{label(tournament.name)}</th>
                    <td>
                      {!advancingKnown(tournament)
                        ? '?'
                        : tournament.advancing_spots === null
                          ? tournament.advancing
                          : `${tournament.advancing} (top ${tournament.advancing_spots})`}
                    </td>
                    <td>{captured(tournament)}</td>
                    <td>{tournament.payouts === null ? '–' : formatMoney(tournament.payouts)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details className="lb-underdog-teams">
            <summary>{`Teams (${teams.length})`}</summary>
            <div className="lb-scroll">
              <table className="lb-table" aria-label="Underdog teams">
                <thead>
                  <tr>
                    <th scope="col">Tournament</th>
                    <th scope="col">Draft</th>
                    <th scope="col">Place</th>
                    <th scope="col">Points</th>
                    <th scope="col">Gap</th>
                    <th scope="col">Payout</th>
                  </tr>
                </thead>
                <tbody>
                  {teams.map((team) => (
                    <tr key={team.draft_id} className={team.advancing ? 'lb-mine' : undefined}>
                      <th scope="row">{label(team.tournament)}</th>
                      <td>
                        <a href={team.link} target="_blank" rel="noopener noreferrer">
                          {team.title === team.tournament ? 'Open draft' : team.title}
                        </a>
                      </td>
                      <td>
                        {team.place === null ? '–' : ordinal(team.place)}
                        {team.advancing && ' Adv.'}
                      </td>
                      <td>{team.points === null ? '–' : team.points.toFixed(2)}</td>
                      <td>{team.margin === null ? '–' : formatSigned(team.margin)}</td>
                      <td>{formatMoney(team.payout)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  )
}

export default UnderdogSection
