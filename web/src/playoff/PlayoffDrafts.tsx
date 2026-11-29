import { useEffect, useState } from 'react'
import { ApiError, fetchPlayoffCombos, refreshPlayoffSheet } from './api'
import ComboGrid from './ComboGrid'
import DraftHelper from './DraftHelper'
import { AFC, NFC } from './teams'
import type { PlayoffCombos } from './types'
import './PlayoffDrafts.css'

const EXCLUDED_KEY = 'playoff-excluded-teams'
const ALL_TEAMS: ReadonlySet<string> = new Set([...AFC, ...NFC])

type Load =
  | { status: 'loading' }
  | { status: 'loaded'; data: PlayoffCombos }
  | { status: 'error'; message: string }

function loadExcluded(): string[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(EXCLUDED_KEY) ?? '[]')
    if (!Array.isArray(saved)) return []
    return saved.filter((team): team is string => typeof team === 'string' && ALL_TEAMS.has(team))
  } catch {
    return []
  }
}

function saveExcluded(teams: readonly string[]) {
  try {
    localStorage.setItem(EXCLUDED_KEY, JSON.stringify(teams))
  } catch {
    // Storage can be unavailable (private windows); the choice just won't be remembered.
  }
}

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong loading combos'
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
}

interface TeamTogglesProps {
  label: string
  teams: readonly string[]
  excluded: readonly string[]
  onToggle: (team: string) => void
}

function TeamToggles({ label, teams, excluded, onToggle }: TeamTogglesProps) {
  return (
    <div className="team-toggles" role="group" aria-label={label}>
      <span className="team-toggles-label">{label}</span>
      {teams.map((team) => (
        <button
          key={team}
          type="button"
          aria-pressed={excluded.includes(team)}
          onClick={() => onToggle(team)}
        >
          {team}
        </button>
      ))}
    </div>
  )
}

function PlayoffDrafts() {
  const [excluded, setExcluded] = useState<string[]>(loadExcluded)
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

  function toggleTeam(team: string) {
    const next = excluded.includes(team)
      ? excluded.filter((other) => other !== team)
      : [...excluded, team].sort()
    setExcluded(next)
    saveExcluded(next)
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

      <fieldset className="playoff-excluded">
        <legend>Teams expected to miss the playoffs</legend>
        <TeamToggles label="AFC" teams={AFC} excluded={excluded} onToggle={toggleTeam} />
        <TeamToggles label="NFC" teams={NFC} excluded={excluded} onToggle={toggleTeam} />
      </fieldset>

      <DraftHelper excluded={excluded} />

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
