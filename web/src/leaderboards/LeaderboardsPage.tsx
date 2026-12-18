import { type SyntheticEvent, useCallback, useEffect, useState } from 'react'
import { ApiError } from '../playoff/api'
import {
  fetchDashboard,
  fetchDrafters,
  fetchRound,
  fetchSyncStatus,
  fetchTopWeeks,
  fetchUnderdog,
  markAdvancement,
  startSync,
} from './api'
import DraftersSection from './DraftersSection'
import LeagueCard from './LeagueCard'
import { useRememberedOpen } from './rememberedOpen'
import RoundSection from './RoundSection'
import UnderdogSection from './UnderdogSection'
import {
  DEFAULT_LOOKBACK,
  LOOKBACKS,
  SORT_LABELS,
  STATUSES,
  STATUS_LABELS,
  changeClass,
  expectedByWeek,
  formatMoney,
  formatOdds,
  formatOddsChange,
  formatSigned,
  latestWeek,
  onesToWatch,
  ordinal,
  savedAt,
  sheetRows,
  siteTotals,
  type SiteTotal,
  type SiteTournament,
  tournamentRows,
  shortName,
  sortCards,
  summarize,
  type Tournament,
  tournaments,
  type SortMode,
} from './stats'
import type { AdvancementResult, LeaderboardDashboard, SyncStatus, TopWeekScore } from './types'
import './Leaderboards.css'

const PAGE_SIZE = 24
export const SYNC_POLL_MS = 3000
const ALL = 'All'
const VIEW_KEY = 'leaderboards-view'
const BY_TOURNAMENT_KEY = 'leaderboards-by-tournament-open'
const SEASON_OPEN_KEY = 'leaderboards-regular-season-open'
const LIVE_ROUND = 2
const SORTS = Object.keys(SORT_LABELS) as SortMode[]

type Load =
  | { status: 'loading' }
  | { status: 'loaded'; data: LeaderboardDashboard }
  | { status: 'error'; message: string }

interface View {
  tournament: string
  sort: SortMode
  lookback: number
  showAll: boolean
}

const DEFAULT_VIEW: View = {
  tournament: ALL,
  sort: 'odds',
  lookback: DEFAULT_LOOKBACK,
  showAll: false,
}

function loadView(): View {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(VIEW_KEY) ?? '{}')
    if (typeof saved !== 'object' || saved === null) return DEFAULT_VIEW
    const { tournament, sort, lookback, showAll } = saved as Partial<Record<keyof View, unknown>>
    return {
      tournament: typeof tournament === 'string' ? tournament : ALL,
      sort: SORTS.includes(sort as SortMode) ? (sort as SortMode) : DEFAULT_VIEW.sort,
      lookback: LOOKBACKS.includes(lookback as number) ? (lookback as number) : DEFAULT_LOOKBACK,
      showAll: showAll === true,
    }
  } catch {
    return DEFAULT_VIEW
  }
}

const fetchLiveRound = () => fetchRound(LIVE_ROUND)

function loadSeasonOpen(): boolean | null {
  try {
    const saved = localStorage.getItem(SEASON_OPEN_KEY)
    return saved === null ? null : saved === 'true'
  } catch {
    return null
  }
}

function saveView(view: View) {
  try {
    localStorage.setItem(VIEW_KEY, JSON.stringify(view))
  } catch {
    // Storage can be unavailable (private windows); the view just won't be remembered.
  }
}

interface ByTournamentProps {
  groups: Tournament[]
  others: SiteTournament[]
}

function ByTournament({ groups, others }: ByTournamentProps) {
  const [open, toggle] = useRememberedOpen(BY_TOURNAMENT_KEY)
  const [copy, setCopy] = useState<'idle' | 'copied' | 'failed'>('idle')
  const rows = sheetRows(groups, others)

  async function copyAdvancing() {
    try {
      await navigator.clipboard.writeText(rows.map((row) => row.advancing ?? '').join('\n'))
      setCopy('copied')
    } catch {
      setCopy('failed')
    }
    window.setTimeout(() => setCopy('idle'), 2000)
  }

  const blank = rows.filter((row) => row.advancing === null).map((row) => row.label)

  return (
    <details className="lb-by-tournament" open={open} onToggle={toggle}>
      <summary>Advancing by tournament</summary>
      <button type="button" onClick={copyAdvancing}>
        {copy === 'copied' ? 'Copied' : copy === 'failed' ? "Couldn't copy" : 'Copy advancing'}
      </button>
      <p className="playoff-muted">
        {`Copies one line per Advancement info row, ${rows[0]?.label} through ${rows.at(-1)?.label}.`}
        {blank.length > 0 && ` No data yet, copied as blank lines: ${blank.join(', ')}.`}
      </p>
      <table className="lb-table" aria-label="Advancing by tournament">
        <thead>
          <tr>
            <th scope="col">Tournament</th>
            <th scope="col">Advancing</th>
            <th scope="col">Entries</th>
          </tr>
        </thead>
        <tbody>
          {tournamentRows(groups, others).map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.label}</th>
              <td>{row.advancing}</td>
              <td>{row.entries}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  )
}

function useSiteBoard<Board>(
  fetchBoard: () => Promise<Board>,
): [Board | null, string | null, () => void] {
  const [board, setBoard] = useState<Board | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const [reloads, setReloads] = useState(0)
  const reload = useCallback(() => setReloads((count) => count + 1), [])

  useEffect(() => {
    let ignore = false
    fetchBoard().then(
      (data) => {
        if (!ignore) {
          setBoard(data)
          setFailed(null)
        }
      },
      (error: unknown) => {
        if (!ignore) setFailed(errorMessage(error))
      },
    )
    return () => {
      ignore = true
    }
  }, [fetchBoard, reloads])

  return [board, failed, reload]
}

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong loading the leaderboards'
}

interface BarsProps {
  label: string
  bars: { key: string; label: string; value: number; shown: string; highlight: boolean }[]
  max: number
}

function Bars({ label, bars, max }: BarsProps) {
  return (
    <div className="lb-bars" role="img" aria-label={label}>
      {bars.map((bar) => (
        <div key={bar.key} className="lb-bar" title={`${bar.label}: ${bar.shown}`}>
          <span className="lb-bar-value">{bar.shown}</span>
          <span
            className={`lb-bar-fill${bar.highlight ? ' lb-bar-highlight' : ''}`}
            style={{ height: `${max > 0 ? (bar.value / max) * 100 : 0}%` }}
          />
          <span className="lb-bar-label">{bar.label}</span>
        </div>
      ))}
    </div>
  )
}

function TopWeeks() {
  const [mine, setMine] = useState(false)
  const [scores, setScores] = useState<TopWeekScore[] | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  useEffect(() => {
    let ignore = false
    fetchTopWeeks(mine).then(
      (data) => {
        if (!ignore) {
          setScores(data.scores)
          setFailed(null)
        }
      },
      (error: unknown) => {
        if (!ignore) setFailed(errorMessage(error))
      },
    )
    return () => {
      ignore = true
    }
  }, [mine])

  return (
    <section className="lb-section" aria-labelledby="top-weeks-heading">
      <div className="lb-section-header">
        <h3 id="top-weeks-heading">Top single weeks</h3>
        <div className="segmented" role="group" aria-label="Whose weeks">
          <button type="button" aria-pressed={!mine} onClick={() => setMine(false)}>
            Everyone
          </button>
          <button type="button" aria-pressed={mine} onClick={() => setMine(true)}>
            Mine
          </button>
        </div>
      </div>
      {failed && <p role="alert">{failed}</p>}
      {scores && (
        <div className="lb-scroll">
          <table className="lb-table" aria-label="Top single weeks">
            <thead>
              <tr>
                <th scope="col">Team</th>
                <th scope="col">Points</th>
                <th scope="col">Week</th>
                <th scope="col">Wk rank</th>
                <th scope="col">Tournament</th>
              </tr>
            </thead>
            <tbody>
              {scores.map((score) => (
                <tr
                  key={`${score.league_id}-${score.week}-${score.username}-${score.points}`}
                  className={score.mine && !mine ? 'lb-mine' : undefined}
                >
                  <th scope="row">{score.mine ? 'You' : score.username}</th>
                  <td>{score.points.toFixed(2)}</td>
                  <td>{score.week}</td>
                  <td>
                    {score.weekly_rank === null
                      ? '–'
                      : `${score.weekly_rank}/${score.league_size ?? '?'}`}
                  </td>
                  <td>{shortName(score.contest_name)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

interface SyncControlProps {
  leagues: number
  pods: number
  onDone: () => void
}

function SyncControl({ leagues, pods, onDone }: SyncControlProps) {
  const [status, setStatus] = useState<SyncStatus | null>(null)
  const [failed, setFailed] = useState<string | null>(null)
  const running = status?.state === 'running'

  useEffect(() => {
    let ignore = false
    fetchSyncStatus().then(
      (next) => {
        if (!ignore) setStatus(next)
      },
      () => {},
    )
    return () => {
      ignore = true
    }
  }, [])

  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => {
      fetchSyncStatus().then(
        (next) => {
          setStatus(next)
          if (next.state === 'done') onDone()
        },
        (error: unknown) => setFailed(errorMessage(error)),
      )
    }, SYNC_POLL_MS)
    return () => window.clearInterval(timer)
  }, [running, onDone])

  async function sync() {
    const requests = leagues * 2 + leagues + pods + 1
    const ok = window.confirm(
      `This calls DraftKings about ${requests.toLocaleString()} times and takes a few minutes. Sync now?`,
    )
    if (!ok) return
    setFailed(null)
    try {
      setStatus(await startSync())
    } catch (error) {
      setFailed(errorMessage(error))
    }
  }

  return (
    <div className="lb-sync">
      <button type="button" onClick={sync} disabled={running}>
        {running ? 'Syncing…' : 'Sync from DraftKings'}
      </button>
      {running && <p role="status">{`Syncing: ${status.message ?? 'starting'}`}</p>}
      {status?.state === 'done' && status.finished_at && (
        <p className="playoff-muted">
          {`Last sync ${savedAt(status.finished_at)}: ${status.message ?? 'done'}`}
          {status.failures.length > 0 && `, ${status.failures.length} failed`}
        </p>
      )}
      {status?.state === 'failed' && <p role="alert">{status.message}</p>}
      {failed && <p role="alert">{failed}</p>}
    </div>
  )
}

function advancementSummary(result: AdvancementResult): string {
  const teams = `${result.advanced} of ${result.teams} DraftKings teams advanced`
  const written = result.written === 1 ? '1 cell updated' : `${result.written} cells updated`
  const skipped = [
    result.not_final > 0 && `${result.not_final} not final yet`,
    result.not_stored > 0 && `${result.not_stored} not in the stored leagues`,
  ].filter(Boolean)
  return `${teams}; ${written}${skipped.length > 0 ? ` (${skipped.join(', ')})` : ''}.`
}

function AdvancementControl() {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<AdvancementResult | null>(null)
  const [failed, setFailed] = useState<string | null>(null)

  async function mark() {
    const ok = window.confirm(
      'This writes each DraftKings team’s Regular Season Place and Adv. to Quarterfinals to your season sheet. Mark now?',
    )
    if (!ok) return
    setBusy(true)
    setFailed(null)
    setResult(null)
    try {
      setResult(await markAdvancement())
    } catch (error) {
      setFailed(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="lb-sync">
      <button type="button" onClick={mark} disabled={busy}>
        {busy ? 'Marking…' : 'Mark who advanced'}
      </button>
      {result && <p role="status">{advancementSummary(result)}</p>}
      {failed && <p role="alert">{failed}</p>}
    </div>
  )
}

function LeaderboardsPage() {
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [view, setView] = useState<View>(loadView)
  const [shown, setShown] = useState(PAGE_SIZE)
  const [reloads, setReloads] = useState(0)
  const reload = useCallback(() => setReloads((count) => count + 1), [])
  const [underdog, underdogFailed, reloadUnderdog] = useSiteBoard(fetchUnderdog)
  const [drafters, draftersFailed, reloadDrafters] = useSiteBoard(fetchDrafters)
  const [round, , reloadRound] = useSiteBoard(fetchLiveRound)
  const [seasonChoice, setSeasonChoice] = useState<boolean | null>(loadSeasonOpen)
  const seasonOpen = seasonChoice ?? !(round !== null && round.pods.length > 0)
  const synced = useCallback(() => {
    reload()
    reloadRound()
  }, [reload, reloadRound])

  function toggleSeason(event: SyntheticEvent<HTMLDetailsElement>) {
    const next = event.currentTarget.open
    if (next === seasonOpen) return
    setSeasonChoice(next)
    try {
      localStorage.setItem(SEASON_OPEN_KEY, String(next))
    } catch {
      // Storage can be unavailable (private windows); the choice just won't be remembered.
    }
  }

  useEffect(() => {
    let ignore = false
    fetchDashboard().then(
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
  }, [reloads])

  function change(next: Partial<View>) {
    const updated = { ...view, ...next }
    setView(updated)
    saveView(updated)
    setShown(PAGE_SIZE)
  }

  if (load.status === 'loading') return <p>Loading leaderboards…</p>
  if (load.status === 'error') return <p role="alert">{load.message}</p>

  const all = load.data.leagues
  const groups = tournaments(all)
  const tournament = groups.some((group) => group.name === view.tournament) ? view.tournament : ALL
  const cards = tournament === ALL ? all : all.filter((card) => card.contest_name === tournament)
  const summary = summarize(cards)
  const others: SiteTournament[] = [
    ...(underdog?.tournaments ?? []).map((row) => ({
      site: 'Underdog',
      name: row.name,
      advancing: row.advancing,
      entries: row.entries ?? row.captured,
      payouts: row.payouts ?? 0,
    })),
    ...(drafters?.tournaments ?? []).map((row) => ({
      site: 'Drafters',
      name: row.name,
      advancing: row.advancing,
      entries: row.entries,
      payouts: row.payouts,
    })),
  ]
  const sites = siteTotals(others)
  const shownSites = tournament === ALL ? sites : []
  const totalOf = (rows: SiteTotal[], field: 'advancing' | 'entries' | 'payouts') =>
    rows.reduce((sum, row) => sum + row[field], 0)
  const allAdvancing =
    all.filter((card) => card.rank <= card.advancing_spots).length + totalOf(sites, 'advancing')
  const allEntries = all.length + totalOf(sites, 'entries')
  const advancingParts = shownSites
    .filter((row) => row.entries > 0)
    .map((row) => `${row.site} ${row.advancing} of ${row.entries}`)
  const winningParts = shownSites
    .filter((row) => row.payouts > 0)
    .map((row) => `${row.site} ${formatMoney(row.payouts)}`)
  const sorted = sortCards(cards, view.sort, view.lookback)
  const trend = expectedByWeek(cards)
  const watch = onesToWatch(cards, view.lookback)
  const week = latestWeek(cards)
  const peak = Math.max(0, ...trend.map((point) => point.expected))

  return (
    <section className="leaderboards" aria-labelledby="leaderboards-heading">
      <div className="lb-title">
        <h2 id="leaderboards-heading">
          Leaderboards {week !== null && <span className="playoff-muted">{`week ${week}`}</span>}
        </h2>
        <p className="playoff-muted">
          {`${all.length} leagues. `}
          {load.data.fetched_at
            ? `Saved standings from ${savedAt(load.data.fetched_at)}.`
            : 'Standings have not been pulled from DraftKings yet.'}
        </p>
        <SyncControl leagues={all.length} pods={round?.pods.length ?? 0} onDone={synced} />
        <AdvancementControl />
      </div>

      <RoundSection round={LIVE_ROUND} board={round} />
      <UnderdogSection board={underdog} failed={underdogFailed} onImported={reloadUnderdog} />
      <DraftersSection board={drafters} failed={draftersFailed} onImported={reloadDrafters} />

      <details className="lb-regular-season" open={seasonOpen} onToggle={toggleSeason}>
        <summary>
          <h3 id="regular-season-heading">Regular season</h3>
        </summary>
        <div className="lb-controls">
          <label>
            Tournament
            <select
              value={tournament}
              onChange={(event) => change({ tournament: event.target.value })}
            >
              <option
                value={ALL}
              >{`All tournaments (${allAdvancing}/${allEntries} advancing)`}</option>
              {groups.map((group) => (
                <option key={group.name} value={group.name}>
                  {`${group.label} (${group.advancing}/${group.entries})`}
                </option>
              ))}
            </select>
          </label>
          <div className="lb-control">
            <span id="sort-label">Sort</span>
            <div className="segmented" role="group" aria-labelledby="sort-label">
              {SORTS.map((mode) => (
                <button
                  key={mode}
                  type="button"
                  aria-pressed={view.sort === mode}
                  onClick={() => change({ sort: mode })}
                >
                  {SORT_LABELS[mode]}
                </button>
              ))}
            </div>
          </div>
          <div className="lb-control">
            <span id="lookback-label">Lookback</span>
            <div className="segmented" role="group" aria-labelledby="lookback-label">
              {LOOKBACKS.map((weeks) => (
                <button
                  key={weeks}
                  type="button"
                  aria-pressed={view.lookback === weeks}
                  onClick={() => change({ lookback: weeks })}
                >
                  {`${weeks} wk`}
                </button>
              ))}
            </div>
          </div>
          <div className="lb-control">
            <span id="show-label">Show</span>
            <div className="segmented" role="group" aria-labelledby="show-label">
              <button
                type="button"
                aria-pressed={!view.showAll}
                onClick={() => change({ showAll: false })}
              >
                {`Top ${PAGE_SIZE}`}
              </button>
              <button
                type="button"
                aria-pressed={view.showAll}
                onClick={() => change({ showAll: true })}
              >
                All
              </button>
            </div>
          </div>
        </div>

        <ByTournament groups={groups} others={others} />

        <dl className="lb-tiles">
          <div>
            <dt>Advancing now</dt>
            <dd className="lb-tile-value">
              {summary.advancing + totalOf(shownSites, 'advancing')}
              <span className="playoff-muted">{` of ${summary.leagues + totalOf(shownSites, 'entries')}`}</span>
            </dd>
            {advancingParts.length > 0 && (
              <dd className="playoff-muted">
                {`DraftKings ${summary.advancing} of ${summary.leagues}, ${advancingParts.join(', ')}`}
              </dd>
            )}
          </div>
          <div>
            <dt>Currently winning</dt>
            <dd className="lb-tile-value">
              {formatMoney(summary.winning + totalOf(shownSites, 'payouts'))}
            </dd>
            <dd className="playoff-muted">
              {winningParts.length > 0
                ? `DraftKings ${formatMoney(summary.winning)} in ${summary.winningLeagues} of ${summary.leagues}, ${winningParts.join(', ')}`
                : `in ${summary.winningLeagues} of ${summary.leagues}`}
            </dd>
          </div>
          <div>
            <dt>Expected to advance</dt>
            <dd className="lb-tile-value">{summary.expected.toFixed(1)}</dd>
            {summary.expectedChange !== null && (
              <dd className={changeClass(summary.expectedChange, 1)}>
                {`${formatSigned(summary.expectedChange)} since last week`}
              </dd>
            )}
          </div>
          <div>
            <dt>{week === null ? 'Won the week' : `Won week ${week}`}</dt>
            <dd className="lb-tile-value">{summary.wonLatestWeek}</dd>
          </div>
          <div>
            <dt>Status</dt>
            <dd className="lb-statuses">
              {STATUSES.map((status) => (
                <span key={status} className={`lb-status status-${status}`}>
                  {`${STATUS_LABELS[status]} ${summary.statusCounts[status]}`}
                </span>
              ))}
            </dd>
          </div>
        </dl>

        <div className="lb-charts">
          <section className="lb-section" aria-labelledby="trend-heading">
            <h3 id="trend-heading">Expected advancers by week</h3>
            <Bars
              label={`Expected advancers by week: ${trend.map((point) => `week ${point.week} ${point.expected.toFixed(1)}`).join(', ')}`}
              max={Math.max(peak, 1)}
              bars={trend.map((point, index) => ({
                key: String(point.week),
                label: String(point.week),
                value: point.expected,
                shown:
                  index === 0 || index === trend.length - 1 || point.expected === peak
                    ? point.expected.toFixed(1)
                    : '',
                highlight: index === trend.length - 1,
              }))}
            />
          </section>
          <section className="lb-section" aria-labelledby="places-heading">
            <h3 id="places-heading">Where you stand</h3>
            <Bars
              label={`Leagues by place: ${summary.placeCounts.map((count, index) => `${ordinal(index + 1)} ${count}`).join(', ')}`}
              max={Math.max(1, ...summary.placeCounts)}
              bars={summary.placeCounts.map((count, index) => ({
                key: String(index + 1),
                label: ordinal(index + 1),
                value: count,
                shown: String(count),
                highlight: index < 2,
              }))}
            />
            {summary.scoreStats && (
              <p className="playoff-muted">
                {`1st place: high ${summary.scoreStats[0].max.toFixed(1)}, average ${summary.scoreStats[0].average.toFixed(1)}, low ${summary.scoreStats[0].low.toFixed(1)}. 2nd: high ${summary.scoreStats[1].max.toFixed(1)}, average ${summary.scoreStats[1].average.toFixed(1)}, low ${summary.scoreStats[1].low.toFixed(1)}.`}
              </p>
            )}
          </section>
        </div>

        <section className="lb-section" aria-labelledby="watch-heading">
          <h3 id="watch-heading">Ones to watch</h3>
          <p className="playoff-muted">{`Outside the cut and gaining on it over the last ${view.lookback} weeks.`}</p>
          {watch.length === 0 ? (
            <p>None right now.</p>
          ) : (
            <ol className="lb-watch">
              {watch.map(({ card, gained, change: oddsChange }) => (
                <li key={card.league_id}>
                  <a href={card.link} target="_blank" rel="noopener noreferrer">
                    {shortName(card.contest_name)}
                  </a>
                  <span>
                    {`${ordinal(card.rank)}, behind ${Math.abs(card.margin).toFixed(1)}, gained `}
                    <span className="positive">{formatSigned(gained)}</span>
                    {`, ${formatOdds(card.advance_odds ?? 0)} `}
                    {oddsChange && (
                      <span className={changeClass(oddsChange.change)}>
                        {formatOddsChange(oddsChange.change)}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </section>

        <section className="lb-section" aria-labelledby="cards-heading">
          <h3 id="cards-heading">
            Leagues{' '}
            <span className="playoff-muted">{`by ${SORT_LABELS[view.sort].toLowerCase()}`}</span>
          </h3>
          <div className="lb-cards">
            {(view.showAll ? sorted : sorted.slice(0, shown)).map((card) => (
              <LeagueCard key={card.league_id} card={card} lookback={view.lookback} />
            ))}
          </div>
          {!view.showAll && shown < sorted.length && (
            <button type="button" className="lb-more" onClick={() => setShown(shown + PAGE_SIZE)}>
              {`Show ${Math.min(PAGE_SIZE, sorted.length - shown)} more of ${sorted.length - shown}`}
            </button>
          )}
        </section>

        <TopWeeks />
      </details>
    </section>
  )
}

export default LeaderboardsPage
