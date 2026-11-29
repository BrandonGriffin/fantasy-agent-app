import { useEffect, useRef, useState } from 'react'
import { ApiError, fetchLiveDraft, fetchMyDrafts } from './api'
import type { EnteredDraft, LiveDraftResponse } from './types'

const SELECTED_KEY = 'playoff-dk-draft'
export const REFRESH_COOLDOWN_MS = 3000

interface Selected {
  contest_key: string
  entry_key: string
}

type DraftsList =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'loaded'; drafts: EnteredDraft[] }
  | { status: 'error'; message: string }

function loadSelected(): Selected | null {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(SELECTED_KEY) ?? 'null')
    if (typeof saved !== 'object' || saved === null) return null
    const { contest_key, entry_key } = saved as Partial<Record<keyof Selected, unknown>>
    if (typeof contest_key !== 'string' || typeof entry_key !== 'string') return null
    return { contest_key, entry_key }
  } catch {
    return null
  }
}

function saveSelected(selected: Selected) {
  try {
    localStorage.setItem(SELECTED_KEY, JSON.stringify(selected))
  } catch {
    // Storage can be unavailable (private windows); the draft just won't be remembered.
  }
}

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong'
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], {
    hour: 'numeric',
    minute: '2-digit',
    second: '2-digit',
  })
}

function draftLabel(draft: EnteredDraft): string {
  return draft.tournament_name
    ? `${draft.tournament_name} · ${draft.contest_key}`
    : draft.contest_key
}

interface DraftButtonsProps {
  drafts: EnteredDraft[]
  selected: Selected | null
  disabled: boolean
  onPick: (draft: EnteredDraft) => void
}

function DraftButtons({ drafts, selected, disabled, onPick }: DraftButtonsProps) {
  return (
    <div className="live-draft-buttons">
      {drafts.map((draft) => (
        <button
          key={draft.contest_key}
          type="button"
          aria-pressed={selected?.contest_key === draft.contest_key}
          disabled={disabled}
          onClick={() => onPick(draft)}
        >
          {draftLabel(draft)}
        </button>
      ))}
    </div>
  )
}

interface LiveDraftPickerProps {
  onLoad: (draft: LiveDraftResponse) => void
}

function LiveDraftPicker({ onLoad }: LiveDraftPickerProps) {
  const [list, setList] = useState<DraftsList>({ status: 'idle' })
  const [selected, setSelected] = useState<Selected | null>(loadSelected)
  const [loaded, setLoaded] = useState<{ at: string; draft: LiveDraftResponse } | null>(null)
  const [loading, setLoading] = useState(false)
  const [coolingDown, setCoolingDown] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const cooldown = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(
    () => () => {
      if (cooldown.current !== null) clearTimeout(cooldown.current)
    },
    [],
  )

  async function loadDrafts() {
    setList({ status: 'loading' })
    try {
      const { drafts } = await fetchMyDrafts()
      setList({ status: 'loaded', drafts })
    } catch (error) {
      setList({ status: 'error', message: errorMessage(error) })
    }
  }

  async function loadDraft(target: Selected) {
    setSelected(target)
    saveSelected(target)
    setLoading(true)
    setError(null)
    try {
      const draft = await fetchLiveDraft(target.contest_key, target.entry_key)
      setLoaded({ at: new Date().toISOString(), draft })
      onLoad(draft)
    } catch (error) {
      setError(errorMessage(error))
    } finally {
      setLoading(false)
      setCoolingDown(true)
      if (cooldown.current !== null) clearTimeout(cooldown.current)
      cooldown.current = setTimeout(() => setCoolingDown(false), REFRESH_COOLDOWN_MS)
    }
  }

  const busy = loading || coolingDown
  const fresh = list.status === 'loaded' ? list.drafts.filter((draft) => !draft.in_sheet) : []
  const inSheet = list.status === 'loaded' ? list.drafts.filter((draft) => draft.in_sheet) : []
  const current = loaded?.draft.contest_key === selected?.contest_key ? loaded : null

  return (
    <section className="live-draft" aria-labelledby="live-draft-heading">
      <h4 id="live-draft-heading">DraftKings drafts</h4>
      <div className="live-draft-toolbar">
        <button type="button" onClick={loadDrafts} disabled={list.status === 'loading'}>
          Load my drafts
        </button>
        {selected && (
          <button type="button" onClick={() => loadDraft(selected)} disabled={busy}>
            Refresh picks
          </button>
        )}
      </div>

      {list.status === 'error' && <p role="alert">{list.message}</p>}
      {list.status === 'loaded' && (
        <>
          {fresh.length > 0 ? (
            <div role="group" aria-label="New drafts">
              <span className="live-draft-label">New</span>
              <DraftButtons drafts={fresh} selected={selected} disabled={busy} onPick={loadDraft} />
            </div>
          ) : (
            <p>No drafts missing from the sheet.</p>
          )}
          {inSheet.length > 0 && (
            <details>
              <summary>{`Already in sheet (${inSheet.length})`}</summary>
              <div role="group" aria-label="Drafts already in the sheet">
                <DraftButtons
                  drafts={inSheet}
                  selected={selected}
                  disabled={busy}
                  onPick={loadDraft}
                />
              </div>
            </details>
          )}
        </>
      )}

      {error && <p role="alert">{error}</p>}
      {current && (
        <p className="live-draft-status">
          {[
            `${current.draft.draft.picks.length} picks`,
            `loaded at ${formatTime(current.at)}`,
            ...(current.draft.draft.next_pick_deadline
              ? [`next pick due ${formatTime(current.draft.draft.next_pick_deadline)}`]
              : []),
          ].join(' · ')}
        </p>
      )}
    </section>
  )
}

export default LiveDraftPicker
