import { useEffect, useState } from 'react'
import { ApiError, fetchPlayoffCombos, refreshPlayoffSheet } from './api'
import ComboGrid, { type MatchupOdds } from './ComboGrid'
import DraftHelper from './DraftHelper'
import DraftHistory from './DraftHistory'
import SitePrices from './SitePrices'
import { loadLimits, type PlatformLimits, saveLimits } from './limits'
import PositionLimits from './PositionLimits'
import PlayoffOdds, { type Adjustments, type OddsToggles, type TeamStatus } from './PlayoffOdds'
import { stackTeams } from './roster'
import { AFC, NFC } from './teams'
import type { ComboHealth, PlayoffCombos, PlayoffOdds as Odds } from './types'
import './PlayoffDrafts.css'

const EXCLUDED_KEY = 'playoff-excluded-teams'
const BYES_KEY = 'playoff-bye-teams'
const ADJUSTMENTS_KEY = 'playoff-odds-adjustments'
const TAB_KEY = 'playoff-tab'
const GAPS_SHOWN = 6
const ALL_TEAMS: ReadonlySet<string> = new Set([...AFC, ...NFC])

type Load =
  | { status: 'loading' }
  | { status: 'loaded'; data: PlayoffCombos }
  | { status: 'error'; message: string }

function loadTeams(key: string): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(key) ?? '[]')
    if (!Array.isArray(saved)) return []
    return saved.filter((team): team is string => typeof team === 'string' && ALL_TEAMS.has(team))
  } catch {
    return []
  }
}

function loadAdjustments(): Adjustments {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(ADJUSTMENTS_KEY) ?? '{}')
    if (typeof saved !== 'object' || saved === null || Array.isArray(saved)) return {}
    return Object.fromEntries(
      Object.entries(saved).filter(
        (entry): entry is [string, number] =>
          ALL_TEAMS.has(entry[0]) && typeof entry[1] === 'number' && Number.isFinite(entry[1]),
      ),
    )
  } catch {
    return {}
  }
}

function saveAdjustments(adjustments: Adjustments) {
  try {
    localStorage.setItem(ADJUSTMENTS_KEY, JSON.stringify(adjustments))
  } catch {
    // Storage can be unavailable (private windows); the adjustments just won't be remembered.
  }
}

function saveTeams(key: string, teams: readonly string[]) {
  try {
    localStorage.setItem(key, JSON.stringify(teams))
  } catch {
    // Storage can be unavailable (private windows); the choice just won't be remembered.
  }
}

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong loading combos'
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], {
    hour: 'numeric',
    minute: '2-digit',
  })
}

type Tab = 'draft' | 'setup' | 'history' | 'prices'

function loadTab(): Tab {
  try {
    const saved = localStorage.getItem(TAB_KEY)
    return saved === 'setup' || saved === 'history' || saved === 'prices' ? saved : 'draft'
  } catch {
    return 'draft'
  }
}

function saveTab(tab: Tab) {
  try {
    localStorage.setItem(TAB_KEY, tab)
  } catch {
    // Storage can be unavailable (private windows); the tab just won't be remembered.
  }
}

function withTeam(teams: string[], team: string, included: boolean): string[] {
  if (teams.includes(team) === included) return teams
  return included ? [...teams, team].sort() : teams.filter((other) => other !== team)
}

function oddsPercent(share: number): string {
  if (share > 0 && share < 0.005) return '<1%'
  return `${Math.round(share * 100)}%`
}

interface BiggestGapsProps {
  gaps: { afc: string; nfc: string; odds: number }[]
}

function BiggestGaps({ gaps }: BiggestGapsProps) {
  return (
    <aside className="combo-gaps" aria-labelledby="combo-gaps-heading">
      <h4 id="combo-gaps-heading">Biggest gaps</h4>
      <p className="playoff-muted">Likeliest Super Bowls you don't have a roster for yet.</p>
      {gaps.length === 0 ? (
        <p>None: you have every likely matchup.</p>
      ) : (
        <ol>
          {gaps.map((gap) => (
            <li key={`${gap.afc}-${gap.nfc}`}>
              {`${gap.afc} vs ${gap.nfc} `}
              <span className="playoff-muted">{oddsPercent(gap.odds)}</span>
            </li>
          ))}
        </ol>
      )}
    </aside>
  )
}

const HEALTH_SHOWN = 12

interface ComboHealthTableProps {
  health: readonly ComboHealth[]
}

function ComboHealthTable({ health }: ComboHealthTableProps) {
  const thinnest = health.slice(0, HEALTH_SHOWN)
  return (
    <section className="combo-health">
      <h4 id="combo-health-heading">Thinnest combos</h4>
      <p className="playoff-muted">
        Likely Super Bowls least sure to survive Wild Card week: coverage is the chance at least one
        of your rosters with the combo advances from its pod.
      </p>
      <table aria-labelledby="combo-health-heading">
        <thead>
          <tr>
            <th scope="col">Combo</th>
            <th scope="col">SB odds</th>
            <th scope="col">Rosters</th>
            <th scope="col">Best</th>
            <th scope="col">Coverage</th>
          </tr>
        </thead>
        <tbody>
          {thinnest.map((combo) => (
            <tr key={`${combo.main}-${combo.secondary}`}>
              <th scope="row">{`${combo.main} QB + ${combo.secondary}`}</th>
              <td>{combo.super_bowl_odds == null ? '–' : oddsPercent(combo.super_bowl_odds)}</td>
              <td>{combo.rosters}</td>
              <td>{combo.best == null ? '–' : `${Math.round(combo.best * 100)}%`}</td>
              <td>{`${Math.round(combo.coverage * 100)}%`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function PlayoffDrafts() {
  const [excluded, setExcluded] = useState<string[]>(() => loadTeams(EXCLUDED_KEY))
  const [byes, setByes] = useState<string[]>(() => loadTeams(BYES_KEY))
  const [limits, setLimits] = useState<PlatformLimits>(loadLimits)
  const [adjustments, setAdjustments] = useState<Adjustments>(loadAdjustments)
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [reloads, setReloads] = useState(0)
  const [refreshing, setRefreshing] = useState(false)
  const [tab, setTab] = useState<Tab>(loadTab)
  const [historyOpened, setHistoryOpened] = useState(tab === 'history')
  const [pricesOpened, setPricesOpened] = useState(tab === 'prices')
  const [odds, setOdds] = useState<Odds | null>(null)
  const [stack, setStack] = useState<string[]>([])

  useEffect(() => {
    let ignore = false
    fetchPlayoffCombos(excluded).then(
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
  }, [excluded, reloads])

  function showTab(next: Tab) {
    setTab(next)
    saveTab(next)
    if (next === 'history') setHistoryOpened(true)
    if (next === 'prices') setPricesOpened(true)
  }

  function setStatus(team: string, status: TeamStatus) {
    const nextExcluded = withTeam(excluded, team, status === 'out')
    const nextByes = withTeam(byes, team, status === 'bye')
    if (nextExcluded !== excluded) {
      setExcluded(nextExcluded)
      saveTeams(EXCLUDED_KEY, nextExcluded)
    }
    if (nextByes !== byes) {
      setByes(nextByes)
      saveTeams(BYES_KEY, nextByes)
    }
  }

  function adjust(next: Adjustments) {
    setAdjustments(next)
    saveAdjustments(next)
  }

  function applyOdds(toggles: OddsToggles) {
    setExcluded(toggles.excluded)
    saveTeams(EXCLUDED_KEY, toggles.excluded)
    setByes(toggles.byes)
    saveTeams(BYES_KEY, toggles.byes)
  }

  async function rereadSheet() {
    setRefreshing(true)
    try {
      await refreshPlayoffSheet()
      setReloads((count) => count + 1)
    } catch (error) {
      setLoad({ status: 'error', message: errorMessage(error) })
    } finally {
      setRefreshing(false)
    }
  }

  const strength = new Map(odds?.teams.map((team) => [team.team, team.super_bowl]) ?? [])
  const strongestFirst = (teams: readonly string[]) =>
    teams
      .filter((team) => !excluded.includes(team))
      .sort((one, other) => (strength.get(other) ?? 0) - (strength.get(one) ?? 0))
  const afc = strongestFirst(AFC)
  const nfc = strongestFirst(NFC)
  const possible = afc.length * nfc.length * 2

  const matchups = new Map(odds?.super_bowls.map((game) => [`${game.afc}-${game.nfc}`, game.odds]))
  const afcQbOdds: MatchupOdds = (main, secondary) =>
    odds ? (matchups.get(`${main}-${secondary}`) ?? 0) : undefined
  const nfcQbOdds: MatchupOdds = (main, secondary) =>
    odds ? (matchups.get(`${secondary}-${main}`) ?? 0) : undefined

  const covered = new Set(
    load.status === 'loaded'
      ? load.data.combos.map((combo) => `${combo.main}-${combo.secondary}`)
      : [],
  )
  const gaps = (odds?.super_bowls ?? [])
    .filter(
      (game) =>
        game.odds > 0 &&
        afc.includes(game.afc) &&
        nfc.includes(game.nfc) &&
        !covered.has(`${game.afc}-${game.nfc}`) &&
        !covered.has(`${game.nfc}-${game.afc}`),
    )
    .sort((one, other) => other.odds - one.odds)
    .slice(0, GAPS_SHOWN)

  return (
    <section className="playoff-drafts" aria-labelledby="playoff-drafts-heading">
      <h2 id="playoff-drafts-heading">Playoff drafts</h2>

      <div className="playoff-tabs-bar">
        <div className="playoff-tabs" role="tablist" aria-label="Playoff drafts">
          <button
            type="button"
            role="tab"
            id="playoff-tab-draft"
            aria-selected={tab === 'draft'}
            aria-controls="playoff-panel-draft"
            onClick={() => showTab('draft')}
          >
            Draft
          </button>
          <button
            type="button"
            role="tab"
            id="playoff-tab-setup"
            aria-selected={tab === 'setup'}
            aria-controls="playoff-panel-setup"
            onClick={() => showTab('setup')}
          >
            Season setup
          </button>
          <button
            type="button"
            role="tab"
            id="playoff-tab-history"
            aria-selected={tab === 'history'}
            aria-controls="playoff-panel-history"
            onClick={() => showTab('history')}
          >
            Draft history
          </button>
          <button
            type="button"
            role="tab"
            id="playoff-tab-prices"
            aria-selected={tab === 'prices'}
            aria-controls="playoff-panel-prices"
            onClick={() => showTab('prices')}
          >
            Prices
          </button>
        </div>
        <div className="playoff-freshness">
          {load.status === 'loaded' && (
            <span>
              {`Sheet read at ${formatTime(load.data.fetched_at)}`}
              {odds && `, ESPN odds at ${formatTime(odds.fetched_at)}`}
            </span>
          )}
          <button type="button" onClick={rereadSheet} disabled={refreshing}>
            Re-read sheet
          </button>
        </div>
      </div>

      <div
        role="tabpanel"
        id="playoff-panel-draft"
        aria-labelledby="playoff-tab-draft"
        hidden={tab !== 'draft'}
      >
        <DraftHelper
          excluded={excluded}
          byes={byes}
          adjustments={adjustments}
          limits={limits}
          onRoster={(roster) => setStack(stackTeams(roster))}
        />

        <section className="combo-section" aria-labelledby="combo-grid-heading">
          <h3 id="combo-grid-heading">
            Combo grid
            {load.status === 'loaded' && (
              <span className="playoff-muted">
                {` ${load.data.combos.length} of ${possible} combos covered, ${possible - load.data.combos.length} gaps`}
              </span>
            )}
          </h3>
          {load.status === 'loading' && <p>Loading combos…</p>}
          {load.status === 'error' && <p role="alert">{load.message}</p>}
          {load.status === 'loaded' && (
            <>
              <div className="combo-grids">
                <ComboGrid
                  title="AFC QB, NFC partner"
                  mains={afc}
                  secondaries={nfc}
                  combos={load.data.combos}
                  matchupOdds={afcQbOdds}
                  stack={stack}
                />
                <ComboGrid
                  title="NFC QB, AFC partner"
                  mains={nfc}
                  secondaries={afc}
                  combos={load.data.combos}
                  matchupOdds={nfcQbOdds}
                  stack={stack}
                />
                {odds && <BiggestGaps gaps={gaps} />}
              </div>
              {load.data.health && load.data.health.length > 0 && (
                <ComboHealthTable health={load.data.health} />
              )}
              <p className="playoff-muted">
                {[
                  'Green is rosters you have, darker for more. Red is a gap',
                  odds ? ', deeper red for a likelier Super Bowl.' : '.',
                  ' ★ marks rosters with both QBs.',
                  stack.length > 0 ? ' Gold teams are your stack in this draft.' : '',
                  odds ? ' Teams run strongest to weakest by Super Bowl odds.' : '',
                ].join('')}
              </p>
              {load.data.skipped.length > 0 && (
                <section aria-labelledby="playoff-skipped-heading">
                  <h4 id="playoff-skipped-heading">Sheet rows skipped</h4>
                  <ul>
                    {load.data.skipped.map((block) => (
                      <li key={block.block}>{`Sheet row ${block.sheet_row}: ${block.reason}`}</li>
                    ))}
                  </ul>
                </section>
              )}
            </>
          )}
        </section>
      </div>

      <div
        role="tabpanel"
        id="playoff-panel-setup"
        aria-labelledby="playoff-tab-setup"
        hidden={tab !== 'setup'}
      >
        <PlayoffOdds
          onUse={applyOdds}
          adjustments={adjustments}
          onAdjust={adjust}
          excluded={excluded}
          byes={byes}
          onStatus={setStatus}
          onOdds={setOdds}
        />
        <PositionLimits
          limits={limits}
          onChange={(next) => {
            setLimits(next)
            saveLimits(next)
          }}
        />
      </div>

      <div
        role="tabpanel"
        id="playoff-panel-history"
        aria-labelledby="playoff-tab-history"
        hidden={tab !== 'history'}
      >
        {historyOpened && <DraftHistory />}
      </div>

      <div
        role="tabpanel"
        id="playoff-panel-prices"
        aria-labelledby="playoff-tab-prices"
        hidden={tab !== 'prices'}
      >
        {pricesOpened && <SitePrices />}
      </div>
    </section>
  )
}

export default PlayoffDrafts
