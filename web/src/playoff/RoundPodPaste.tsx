import { useState } from 'react'
import type { FormEvent } from 'react'
import { ApiError, saveRoundPod } from './api'
import type { RoundPodResponse } from './types'

const ROUNDS = [
  { round: 2, name: 'Divisional' },
  { round: 3, name: 'Conference' },
  { round: 4, name: 'Super Bowl' },
]

type Status =
  | { status: 'idle' }
  | { status: 'saving' }
  | { status: 'saved'; result: RoundPodResponse }
  | { status: 'error'; message: string }

function savedMessage({ rosters, included_yours, unmatched }: RoundPodResponse): string {
  const yours = included_yours
    ? 'Your roster matched.'
    : "Your roster wasn't in the paste, so it was added. Check that the others look right."
  const missed = unmatched.length > 0 ? ` Not matched to a player: ${unmatched.join(', ')}.` : ''
  return `Saved a pod of ${rosters} rosters. ${yours}${missed}`
}

interface RoundPodPasteProps {
  contestKey: string
  nextRound: number
  onSaved: () => void
}

export default function RoundPodPaste({ contestKey, nextRound, onSaved }: RoundPodPasteProps) {
  const [round, setRound] = useState(nextRound)
  const [advancing, setAdvancing] = useState(1)
  const [text, setText] = useState('')
  const [status, setStatus] = useState<Status>({ status: 'idle' })

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setStatus({ status: 'saving' })
    try {
      const result = await saveRoundPod(contestKey, { round, advancing, text })
      setStatus({ status: 'saved', result })
      setText('')
      onSaved()
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Could not save the pod'
      setStatus({ status: 'error', message })
    }
  }

  return (
    <form className="board-paste" aria-label="Add a later round's pod" onSubmit={save}>
      <label>
        {"If this team advanced, its next pod's rosters"}
        <textarea
          rows={4}
          placeholder="Copy every roster in the pod, yours included, and paste them here one after another"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      <label>
        Round
        <select value={round} onChange={(event) => setRound(Number(event.target.value))}>
          {ROUNDS.map(({ round: number, name }) => (
            <option key={number} value={number}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Teams advancing
        <input
          type="number"
          min={1}
          required
          value={advancing}
          onChange={(event) => setAdvancing(Number(event.target.value))}
        />
      </label>
      <button type="submit" disabled={text.trim() === '' || status.status === 'saving'}>
        Save pod
      </button>
      {status.status === 'saved' && <p role="status">{savedMessage(status.result)}</p>}
      {status.status === 'error' && <p role="alert">{status.message}</p>}
    </form>
  )
}
