import { useState, type FormEvent } from 'react'
import { ApiError, readBoard } from './api'
import type { BoardResponse } from './types'

const SETTINGS_KEY = 'playoff-ud-board'
const MAX_TEAMS = 20

export interface BoardSettings {
  seat: number
  advancing: number
}

const DEFAULT_SETTINGS: BoardSettings = { seat: 1, advancing: 1 }

type Status =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'loaded'; board: BoardResponse }
  | { status: 'error'; message: string }

function wholeNumber(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 1 && value < MAX_TEAMS
    ? value
    : fallback
}

function loadSettings(): BoardSettings {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? 'null')
    if (typeof saved !== 'object' || saved === null) return DEFAULT_SETTINGS
    const { seat, advancing } = saved as Partial<Record<keyof BoardSettings, unknown>>
    return {
      seat: wholeNumber(seat, DEFAULT_SETTINGS.seat),
      advancing: wholeNumber(advancing, DEFAULT_SETTINGS.advancing),
    }
  } catch {
    return DEFAULT_SETTINGS
  }
}

function saveSettings(settings: BoardSettings) {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings))
  } catch {
    // Storage can be unavailable (private windows); the settings just won't be remembered.
  }
}

function summary({ picks, next_pick, teams, unmatched }: BoardResponse): string {
  const read = `${picks.length} ${picks.length === 1 ? 'pick' : 'picks'} read from ${teams} teams · next pick ${next_pick}`
  return unmatched.length > 0
    ? `${read} · not on the ADP tab: ${unmatched.join(', ')}`
    : `${read} · all matched`
}

interface BoardPasteProps {
  onLoad: (board: BoardResponse, settings: BoardSettings) => void
}

function BoardPaste({ onLoad }: BoardPasteProps) {
  const [text, setText] = useState('')
  const [settings, setSettings] = useState<BoardSettings>(loadSettings)
  const [result, setResult] = useState<Status>({ status: 'idle' })

  function change(next: Partial<BoardSettings>) {
    const updated = { ...settings, ...next }
    setSettings(updated)
    saveSettings(updated)
  }

  async function read(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setResult({ status: 'loading' })
    try {
      const board = await readBoard(text, settings.seat)
      if (settings.advancing >= board.teams) {
        setResult({
          status: 'error',
          message: `Advancing has to be fewer than the ${board.teams} teams on the board`,
        })
        return
      }
      setResult({ status: 'loaded', board })
      onLoad(board, settings)
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Something went wrong'
      setResult({ status: 'error', message })
    }
  }

  return (
    <form className="board-paste" aria-label="Paste an Underdog board" onSubmit={read}>
      <label>
        Underdog draft board
        <textarea
          rows={4}
          placeholder="On the draft page, press Ctrl+A, copy, and paste here"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <div className="board-paste-settings">
        <label>
          My seat
          <input
            type="number"
            min={1}
            max={MAX_TEAMS}
            inputMode="numeric"
            value={settings.seat}
            onChange={(event) => change({ seat: Number(event.target.value) })}
          />
        </label>
        <label>
          Teams advancing
          <input
            type="number"
            min={1}
            max={MAX_TEAMS - 1}
            inputMode="numeric"
            value={settings.advancing}
            onChange={(event) => change({ advancing: Number(event.target.value) })}
          />
        </label>
      </div>
      <button type="submit" disabled={text.trim() === '' || result.status === 'loading'}>
        {result.status === 'loading' ? 'Reading…' : 'Read board'}
      </button>
      {result.status === 'loaded' && (
        <p className="playoff-muted board-paste-summary">{summary(result.board)}</p>
      )}
      {result.status === 'error' && (
        <p role="alert" className="board-paste-error">
          {result.message}
        </p>
      )}
    </form>
  )
}

export default BoardPaste
