import { useState, type FormEvent } from 'react'
import { ApiError, fetchSuggestions } from './api'
import type { PairImpact, Platform, SuggestionsResponse } from './types'

const DRAFT_KEY = 'playoff-draft-in-progress'
const REASONS_SHOWN = 3

interface Draft {
  platform: Platform
  picks: string
  taken: string
}

const EMPTY_DRAFT: Draft = { platform: 'DraftKings', picks: '', taken: '' }

type Result =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'loaded'; data: SuggestionsResponse }
  | { status: 'error'; message: string }

function loadDraft(): Draft {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? 'null')
    if (typeof saved !== 'object' || saved === null) return EMPTY_DRAFT
    const { platform, picks, taken } = saved as Partial<Record<keyof Draft, unknown>>
    return {
      platform: platform === 'Underdog' ? 'Underdog' : 'DraftKings',
      picks: typeof picks === 'string' ? picks : '',
      taken: typeof taken === 'string' ? taken : '',
    }
  } catch {
    return EMPTY_DRAFT
  }
}

function saveDraft(draft: Draft) {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(draft))
  } catch {
    // Storage can be unavailable (private windows); the draft just won't be remembered.
  }
}

function lines(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
}

function reason(impact: PairImpact): string {
  const pair = `${impact.main} → ${impact.secondary}`
  if (impact.ideal) return `Both QBs for ${pair}`
  if (impact.need_after === 0) {
    return `Completes ${pair} (${impact.rosters === 0 ? 'gap' : `have ${impact.rosters}`})`
  }
  return `${pair}: ${impact.need_after} away`
}

interface DraftHelperProps {
  excluded: readonly string[]
}

function DraftHelper({ excluded }: DraftHelperProps) {
  const [draft, setDraft] = useState<Draft>(loadDraft)
  const [result, setResult] = useState<Result>({ status: 'idle' })

  function update(change: Partial<Draft>) {
    const next = { ...draft, ...change }
    setDraft(next)
    saveDraft(next)
  }

  async function suggest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setResult({ status: 'loading' })
    try {
      const data = await fetchSuggestions({
        platform: draft.platform,
        picks: lines(draft.picks),
        taken: lines(draft.taken),
        exclude: [...excluded],
      })
      setResult({ status: 'loaded', data })
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Something went wrong'
      setResult({ status: 'error', message })
    }
  }

  return (
    <section className="draft-helper" aria-labelledby="draft-helper-heading">
      <h3 id="draft-helper-heading">Draft helper</h3>
      <form className="draft-helper-form" onSubmit={suggest}>
        <label>
          Site
          <select
            value={draft.platform}
            onChange={(event) => update({ platform: event.target.value as Platform })}
          >
            <option value="DraftKings">DraftKings</option>
            <option value="Underdog">Underdog</option>
          </select>
        </label>
        <label>
          My picks (one per line)
          <textarea
            rows={6}
            value={draft.picks}
            onChange={(event) => update({ picks: event.target.value })}
          />
        </label>
        <label>
          Taken by others (optional)
          <textarea
            rows={6}
            value={draft.taken}
            onChange={(event) => update({ taken: event.target.value })}
          />
        </label>
        <button type="submit" disabled={result.status === 'loading'}>
          Suggest picks
        </button>
      </form>

      {result.status === 'error' && <p role="alert">{result.message}</p>}
      {result.status === 'loaded' && (
        <>
          {result.data.unknown.length > 0 && (
            <p className="draft-helper-unknown">
              {`Not on the ADP tab: ${result.data.unknown.join(', ')}`}
            </p>
          )}
          <div className="combo-grid-scroll">
            <table className="suggestions" aria-label="Suggested picks">
              <thead>
                <tr>
                  <th scope="col">Player</th>
                  <th scope="col">Pos</th>
                  <th scope="col">Team</th>
                  <th scope="col">ADP</th>
                  <th scope="col">Score</th>
                  <th scope="col">Why</th>
                </tr>
              </thead>
              <tbody>
                {result.data.suggestions.map((suggestion) => (
                  <tr key={`${suggestion.name}-${suggestion.nfl_team}`}>
                    <th scope="row">{suggestion.name}</th>
                    <td>{suggestion.position}</td>
                    <td>{suggestion.nfl_team}</td>
                    <td>{suggestion.adp ?? '–'}</td>
                    <td>{suggestion.score.toFixed(2)}</td>
                    <td>
                      {suggestion.impacts.slice(0, REASONS_SHOWN).map(reason).join('; ')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}

export default DraftHelper
