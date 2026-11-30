import { useEffect, useState } from 'react'
import { ApiError, fetchPlayoffCombos, refreshPlayoffSheet } from './api'
import ComboGrid from './ComboGrid'
import DraftHelper from './DraftHelper'
import PlayoffOdds, { type Adjustments, type OddsToggles } from './PlayoffOdds'
import { AFC, NFC } from './teams'
import type { PlayoffCombos } from './types'
import './PlayoffDrafts.css'

const EXCLUDED_KEY = 'playoff-excluded-teams'
const BYES_KEY = 'playoff-bye-teams'
const ADJUSTMENTS_KEY = 'playoff-odds-adjustments'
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

interface TeamTogglesProps {
  label: string
  teams: readonly string[]
  selected: readonly string[]
  onToggle: (team: string) => void
}

function toggled(teams: readonly string[], team: string): string[] {
  return teams.includes(team) ? teams.filter((other) => other !== team) : [...teams, team].sort()
}

function TeamToggles({ label, teams, selected, onToggle }: TeamTogglesProps) {
  return (
    <div className="team-toggles" role="group" aria-label={label}>
      <span className="team-toggles-label">{label}</span>
      {teams.map((team) => (
        <button
          key={team}
          type="button"
          aria-pressed={selected.includes(team)}
          onClick={() => onToggle(team)}
        >
          {team}
        </button>
      ))}
    </div>
  )
}

function PlayoffDrafts() {
  const [excluded, setExcluded] = useState<string[]>(() => loadTeams(EXCLUDED_KEY))
  const [byes, setByes] = useState<string[]>(() => loadTeams(BYES_KEY))
  const [adjustments, setAdjustments] = useState<Adjustments>(loadAdjustments)
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [reloads, setReloads] = useState(0)
  const [refreshing, setRefreshing] = useState(false)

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

  function toggleExcluded(team: string) {
    const next = toggled(excluded, team)
    setExcluded(next)
    saveTeams(EXCLUDED_KEY, next)
  }

  function toggleBye(team: string) {
    const next = toggled(byes, team)
    setByes(next)
    saveTeams(BYES_KEY, next)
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

  const afc = AFC.filter((team) => !excluded.includes(team))
  const nfc = NFC.filter((team) => !excluded.includes(team))
  const possible = afc.length * nfc.length * 2

  return (
    <section className="playoff-drafts" aria-labelledby="playoff-drafts-heading">
      <h2 id="playoff-drafts-heading">Playoff drafts</h2>

      <div className="playoff-toolbar">
        <button type="button" onClick={rereadSheet} disabled={refreshing}>
          Re-read sheet
        </button>
        {load.status === 'loaded' && <span>Sheet read at {formatTime(load.data.fetched_at)}</span>}
      </div>

      <PlayoffOdds onUse={applyOdds} adjustments={adjustments} onAdjust={adjust} />

      <fieldset className="playoff-excluded">
        <legend>Teams expected to miss the playoffs</legend>
        <TeamToggles label="AFC" teams={AFC} selected={excluded} onToggle={toggleExcluded} />
        <TeamToggles label="NFC" teams={NFC} selected={excluded} onToggle={toggleExcluded} />
      </fieldset>

      <fieldset className="playoff-excluded">
        <legend>Teams expected to get the round-1 bye</legend>
        <TeamToggles label="AFC" teams={AFC} selected={byes} onToggle={toggleBye} />
        <TeamToggles label="NFC" teams={NFC} selected={byes} onToggle={toggleBye} />
      </fieldset>

      <DraftHelper excluded={excluded} byes={byes} adjustments={adjustments} />

      {load.status === 'loading' && <p>Loading combos…</p>}
      {load.status === 'error' && <p role="alert">{load.message}</p>}
      {load.status === 'loaded' && (
        <>
          <p className="playoff-summary">
            {`${load.data.combos.length} of ${possible} combos covered, ${possible - load.data.combos.length} gaps. ★ marks rosters with both QBs.`}
          </p>
          <ComboGrid
            title="AFC QB, NFC partner"
            mains={afc}
            secondaries={nfc}
            combos={load.data.combos}
          />
          <ComboGrid
            title="NFC QB, AFC partner"
            mains={nfc}
            secondaries={afc}
            combos={load.data.combos}
          />
          {load.data.skipped.length > 0 && (
            <section aria-labelledby="playoff-skipped-heading">
              <h3 id="playoff-skipped-heading">Sheet rows skipped</h3>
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
  )
}

export default PlayoffDrafts
