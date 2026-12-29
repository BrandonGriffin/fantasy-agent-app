import { Fragment, useEffect, useState } from 'react'
import { ApiError, fetchDraftHistory } from './api'

import type { DraftHistory as History, DraftHistoryEntry, PodRoster, RoundScore } from './types'

type Load =
  { status: 'loading' } | { status: 'loaded'; data: History } | { status: 'error'; message: string }

type SortKey =
  'drafted' | 'site' | 'league' | 'fee' | 'picks' | 'atLastPick' | 'now' | 'score' | 'wildCard'

interface Sort {
  key: SortKey
  descending: boolean
}

interface Column {
  key: SortKey
  label: string
  value: (entry: DraftHistoryEntry) => number | string | null
}

const COLUMNS: Column[] = [
  { key: 'drafted', label: 'Drafted', value: (entry) => entry.draft_date },
  { key: 'site', label: 'Site', value: (entry) => entry.platform },
  { key: 'league', label: 'League', value: (entry) => entry.league_name.toLowerCase() },
  { key: 'fee', label: 'Fee', value: (entry) => entry.entry_fee_cents },
  { key: 'picks', label: 'Picks', value: (entry) => entry.picks / entry.rounds },
  { key: 'atLastPick', label: 'Advance at your last pick', value: (entry) => entry.drafted },
  { key: 'now', label: 'Advance now', value: (entry) => entry.pod_win },
  {
    key: 'wildCard',
    label: 'Wild Card players (you / pod)',
    value: (entry) => entry.wild_card_players,
  },
]

const SCORE_COLUMN: Column = {
  key: 'score',
  label: 'Score',
  value: (entry) => entry.score?.points ?? null,
}

const DEFAULT_SORT: Sort = { key: 'drafted', descending: true }
const SITES = { DraftKings: 'DK', Underdog: 'UD' } as const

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

function columnsFor(drafts: DraftHistoryEntry[]): Column[] {
  if (drafts.every((entry) => entry.score === null)) return COLUMNS
  const [wildCard, ...rest] = [...COLUMNS].reverse()
  return [...rest.reverse(), SCORE_COLUMN, wildCard]
}

function ordinal(place: number): string {
  return `${place}${{ 1: 'st', 2: 'nd', 3: 'rd' }[place] ?? 'th'}`
}

function standing({ place, margin, players_left, finished }: RoundScore): string {
  const cut =
    margin === null ? '' : `, ${Math.abs(margin).toFixed(1)} ${margin >= 0 ? 'ahead' : 'back'}`
  const left = finished ? '' : `, ${players_left} left`
  return `${ordinal(place)}${cut}${left}`
}

function evenShare({ advancing, pod_size }: DraftHistoryEntry): number {
  return advancing / pod_size
}

function winClass(entry: DraftHistoryEntry): string {
  if (entry.pod_win === null || entry.pod_size === 0) return 'odds-out'
  return entry.pod_win >= evenShare(entry) ? 'history-ahead' : 'history-behind'
}

function summary(drafts: DraftHistoryEntry[]): string | null {
  const simulated = drafts.filter((entry) => entry.pod_win !== null && entry.pod_size > 0)
  if (simulated.length === 0) return null
  const expected = simulated.reduce((total, entry) => total + (entry.pod_win ?? 0), 0)
  const even = simulated.reduce((total, entry) => total + evenShare(entry), 0)
  const pods = simulated.length === 1 ? 'pod' : 'pods'
  return `Across ${simulated.length} ${pods} you're expected to advance ${expected.toFixed(2)}; an even share would be ${even.toFixed(2)}.`
}

function notes(data: History): string {
  const source =
    data.simulation_runs === null
      ? 'Playoff odds unavailable, so pods were not simulated.'
      : `Advance is how often your roster finishes in its pod's advancing spots in Wild Card week (first for DraftKings; for Underdog, as many as you set when pasting the board), over ${data.simulation_runs.toLocaleString()} simulated playoffs from ESPN's odds${data.stats_through_week === null ? '' : ` and stats through week ${data.stats_through_week}`}. Picks not made yet are simulated: yours like the draft helper's, the others by ADP.`
  const scored = data.drafts.some((entry) => entry.score !== null)
    ? " Once the Wild Card round starts, Score is your best lineup's points so far, your place, your distance from the last advancing spot, and how many of your players still have game time left. Advance now keeps those points and simulates the rest. Points come from Sleeper's stats with each site's scoring, so they can differ briefly from the site's."
    : ''
  return `${source}${scored} An even share is the advancing spots over the pod's rosters, 1 in 6 for a DraftKings pod. A DraftKings draft shows a chance once you've loaded it in the draft helper; an Underdog draft once you've pasted its board there with its draft link. The chance at your last pick is saved the first time this page simulates a finished draft. Click a league to see its pod.`
}

function sorted(drafts: DraftHistoryEntry[], sort: Sort): DraftHistoryEntry[] {
  const column =
    [...COLUMNS, SCORE_COLUMN].find((candidate) => candidate.key === sort.key) ?? COLUMNS[0]
  return [...drafts].sort((a, b) => {
    const left = column.value(a)
    const right = column.value(b)
    if (left === null || right === null) {
      if (left === right) return 0
      return left === null ? 1 : -1
    }
    const order = left < right ? -1 : left > right ? 1 : 0
    return sort.descending ? -order : order
  })
}

function nextSort(current: Sort, key: SortKey): Sort {
  if (current.key === key) return { key, descending: !current.descending }
  return { key, descending: key !== 'league' }
}

function pickLabel(overall: number, size: number): string {
  const round = Math.ceil(overall / size)
  const inRound = overall - (round - 1) * size
  return `${round}.${String(inRound).padStart(2, '0')}`
}

function PodView({
  pod,
  platform,
  size,
}: {
  pod: PodRoster[]
  platform: DraftHistoryEntry['platform']
  size: number
}) {
  if (pod.length === 0) {
    const how =
      platform === 'Underdog'
        ? 'paste its board in the draft helper with its draft link'
        : 'load this draft in the draft helper'
    return <p className="playoff-muted">{`No pod yet: ${how}.`}</p>
  }
  return (
    <div className="history-pod">
      {pod.map((roster) => (
        <section
          key={roster.slot}
          className={roster.mine ? 'history-pod-roster history-pod-mine' : 'history-pod-roster'}
          aria-label={`Slot ${roster.slot}`}
        >
          <h4>
            {`Slot ${roster.slot}: ${roster.mine ? 'You' : (roster.drafter ?? (platform === 'Underdog' ? 'Opponent' : 'Not picked yet'))}`}
          </h4>
          <p className="playoff-muted">
            {`Advance ${roster.pod_win === null ? '–' : percent(roster.pod_win)} · `}
            {roster.points === null
              ? `${roster.wild_card_players.toFixed(1)} Wild Card players`
              : `${roster.points.toFixed(1)} points, ${roster.players_left ?? 0} left to play`}
          </p>
          <ol>
            {roster.picks.map((pick) => (
              <li
                key={pick.overall}
                className={pick.simulated ? 'history-pod-simulated' : undefined}
              >
                <span className="history-pod-pick">{pickLabel(pick.overall, size)}</span>
                {` ${pick.name}`}
                <span className="playoff-muted">
                  {` ${[pick.position, pick.nfl_team].filter(Boolean).join(' ')}`}
                  {pick.simulated && ' (simulated)'}
                </span>
                {pick.points !== null && ` ${pick.points.toFixed(1)}`}
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  )
}

export default function DraftHistory() {
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [reloads, setReloads] = useState(0)
  const [sort, setSort] = useState<Sort>(DEFAULT_SORT)
  const [open, setOpen] = useState<string | null>(null)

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

  function toggle(contestKey: string) {
    setOpen(open === contestKey ? null : contestKey)
  }

  const columns = load.status === 'loaded' ? columnsFor(load.data.drafts) : COLUMNS
  const line = load.status === 'loaded' ? summary(load.data.drafts) : null

  return (
    <section className="draft-history" aria-labelledby="draft-history-heading">
      <div className="draft-history-header">
        <h3 id="draft-history-heading">Your drafts</h3>
        <button type="button" onClick={reload} disabled={load.status === 'loading'}>
          Recalculate
        </button>
      </div>
      {load.status === 'loading' && <p className="playoff-muted">Simulating your pods…</p>}
      {load.status === 'error' && <p role="alert">{load.message}</p>}
      {load.status === 'loaded' && load.data.drafts.length === 0 && (
        <p className="playoff-muted">No drafts on the playoff sheet yet.</p>
      )}
      {load.status === 'loaded' && load.data.drafts.length > 0 && (
        <>
          {line && <p>{line}</p>}
          <div className="draft-history-scroll">
            <table className="odds-table draft-history-table" aria-label="Draft history">
              <thead>
                <tr>
                  {columns.map((column) => (
                    <th
                      key={column.key}
                      scope="col"
                      aria-sort={
                        sort.key === column.key
                          ? sort.descending
                            ? 'descending'
                            : 'ascending'
                          : undefined
                      }
                    >
                      <button
                        type="button"
                        className="history-sort"
                        onClick={() => setSort(nextSort(sort, column.key))}
                      >
                        {column.label}
                        {sort.key === column.key && (sort.descending ? ' ▼' : ' ▲')}
                      </button>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {sorted(load.data.drafts, sort).map((entry) => (
                  <Fragment key={entry.contest_key}>
                    <tr>
                      <td>{draftDate(entry.draft_date)}</td>
                      <td>{SITES[entry.platform]}</td>
                      <th scope="row">
                        <button
                          type="button"
                          className="history-league"
                          aria-expanded={open === entry.contest_key}
                          onClick={() => toggle(entry.contest_key)}
                        >
                          {entry.league_name}
                        </button>
                      </th>
                      <td>{fee(entry.entry_fee_cents)}</td>
                      <td>{progress(entry)}</td>
                      <td
                        title={
                          entry.drafted_at ? `Taken ${draftDate(entry.drafted_at)}` : undefined
                        }
                      >
                        {atLastPick(entry)}
                      </td>
                      <td className={winClass(entry)}>
                        {entry.pod_win === null ? '–' : percent(entry.pod_win)}
                        {change(entry) && (
                          <span className="playoff-muted">{` (${change(entry)})`}</span>
                        )}
                      </td>
                      {columns.includes(SCORE_COLUMN) && (
                        <td>
                          {entry.score === null ? '–' : entry.score.points.toFixed(1)}
                          {entry.score && (
                            <span className="playoff-muted">{` (${standing(entry.score)})`}</span>
                          )}
                        </td>
                      )}
                      <td>{wildCard(entry)}</td>
                    </tr>
                    {open === entry.contest_key && (
                      <tr className="history-pod-row">
                        <td colSpan={columns.length}>
                          <PodView
                            pod={entry.pod}
                            platform={entry.platform}
                            size={entry.pod_size}
                          />
                        </td>
                      </tr>
                    )}
                  </Fragment>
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
