import { useEffect, useState } from 'react'
import { ApiError, fetchDraftHistory } from './api'
import type { DraftHistory as History, DraftHistoryEntry } from './types'

type Load =
  { status: 'loading' } | { status: 'loaded'; data: History } | { status: 'error'; message: string }

function percent(share: number): string {
  return `${(share * 100).toFixed(1)}%`
}

function fee(cents: number | null): string {
  return cents === null ? '–' : `$${(cents / 100).toFixed(2)}`
}

function draftDate(isoDate: string): string {
  const [year, month, day] = isoDate.split('-')
  return `${Number(month)}/${Number(day)}/${year}`
}

function progress({ picks, rounds }: DraftHistoryEntry): string {
  return picks >= rounds ? 'Done' : `${picks}/${rounds}`
}

function wildCard({ wild_card_players, pod_wild_card_players }: DraftHistoryEntry): string {
  if (wild_card_players === null) return '–'
  const pod = pod_wild_card_players === null ? '' : ` / ${pod_wild_card_players.toFixed(1)}`
  return `${wild_card_players.toFixed(1)}${pod}`
}

function atLastPick({ drafted }: DraftHistoryEntry): string {
  return drafted === null ? '–' : percent(drafted)
}

function change({ drafted, pod_win }: DraftHistoryEntry): string | null {
  if (drafted === null || pod_win === null) return null
  const points = (pod_win - drafted) * 100
  if (Math.abs(points) < 0.05) return '±0.0'
  return `${points > 0 ? '+' : '−'}${Math.abs(points).toFixed(1)}`
}

function winClass({ pod_win, pod_size }: DraftHistoryEntry): string {
  if (pod_win === null || pod_size === 0) return 'odds-out'
  return pod_win >= 1 / pod_size ? 'history-ahead' : 'history-behind'
}

function summary(drafts: DraftHistoryEntry[]): string | null {
  const simulated = drafts.filter((entry) => entry.pod_win !== null && entry.pod_size > 0)
  if (simulated.length === 0) return null
  const expected = simulated.reduce((total, entry) => total + (entry.pod_win ?? 0), 0)
  const even = simulated.reduce((total, entry) => total + 1 / entry.pod_size, 0)
  const pods = simulated.length === 1 ? 'pod' : 'pods'
  return `Across ${simulated.length} ${pods} you're expected to win ${expected.toFixed(2)}; an even share would be ${even.toFixed(2)}.`
}

function notes(data: History): string {
  const source =
    data.simulation_runs === null
      ? 'Playoff odds unavailable, so pods were not simulated.'
      : `Pod win is how often your roster outscores the other rosters in its pod in Wild Card week, over ${data.simulation_runs.toLocaleString()} simulated playoffs from ESPN's odds${data.stats_through_week === null ? '' : ` and stats through week ${data.stats_through_week}`}. Picks not made yet are simulated: yours like the draft helper's, the others by ADP.`
  return `${source} An even share is 1 in 6. A draft shows a pod win once you've loaded it in the draft helper. The pod win at your last pick is saved when you load a draft after your last pick; drafts finished before then got theirs the first time this page simulated them.`
}

export default function DraftHistory() {
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [reloads, setReloads] = useState(0)

  useEffect(() => {
    let ignore = false
    fetchDraftHistory().then(
      (data) => {
        if (!ignore) setLoad({ status: 'loaded', data })
      },
      (error: unknown) => {
        if (ignore) return
        const message = error instanceof ApiError ? error.message : 'Could not load your drafts'
        setLoad({ status: 'error', message })
      },
    )
    return () => {
      ignore = true
    }
  }, [reloads])

  function reload() {
    setLoad({ status: 'loading' })
    setReloads(reloads + 1)
  }

  const line = load.status === 'loaded' ? summary(load.data.drafts) : null

  return (
    <section className="draft-history" aria-labelledby="draft-history-heading">
      <div className="draft-history-header">
        <h3 id="draft-history-heading">Your DraftKings drafts</h3>
        <button type="button" onClick={reload} disabled={load.status === 'loading'}>
          Recalculate
        </button>
      </div>
      {load.status === 'loading' && <p className="playoff-muted">Simulating your pods…</p>}
      {load.status === 'error' && <p role="alert">{load.message}</p>}
      {load.status === 'loaded' && load.data.drafts.length === 0 && (
        <p className="playoff-muted">No DraftKings drafts on the playoff sheet yet.</p>
      )}
      {load.status === 'loaded' && load.data.drafts.length > 0 && (
        <>
          {line && <p>{line}</p>}
          <div className="draft-history-scroll">
            <table className="odds-table draft-history-table" aria-label="Draft history">
              <thead>
                <tr>
                  <th scope="col">Drafted</th>
                  <th scope="col">League</th>
                  <th scope="col">Fee</th>
                  <th scope="col">Picks</th>
                  <th scope="col">Pod win at your last pick</th>
                  <th scope="col">Pod win now</th>
                  <th scope="col">Wild Card players (you / pod)</th>
                </tr>
              </thead>
              <tbody>
                {load.data.drafts.map((entry) => (
                  <tr key={entry.contest_key}>
                    <td>{draftDate(entry.draft_date)}</td>
                    <th scope="row">{entry.league_name}</th>
                    <td>{fee(entry.entry_fee_cents)}</td>
                    <td>{progress(entry)}</td>
                    <td
                      title={entry.drafted_at ? `Taken ${draftDate(entry.drafted_at)}` : undefined}
                    >
                      {atLastPick(entry)}
                    </td>
                    <td className={winClass(entry)}>
                      {entry.pod_win === null ? '–' : percent(entry.pod_win)}
                      {change(entry) && (
                        <span className="playoff-muted">{` (${change(entry)})`}</span>
                      )}
                    </td>
                    <td>{wildCard(entry)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="playoff-muted">{notes(load.data)}</p>
        </>
      )}
    </section>
  )
}
