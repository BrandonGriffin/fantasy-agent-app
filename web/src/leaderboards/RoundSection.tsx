import { ordinal, savedAt, shortName } from './stats'
import type { PodCard, RoundBoard } from './types'

interface Props {
  round: number
  board: RoundBoard | null
}

function contestLabel(contestName: string): string {
  return shortName(contestName).replace(/\s*\(Round \d+\)$/, '')
}

function standingText(pod: PodCard): string | null {
  if (pod.rank === null || pod.points === null) return null
  return `${ordinal(pod.rank)} of ${pod.entrants}, ${pod.points.toFixed(2)} pts`
}

function marginText(pod: PodCard): string | null {
  if (pod.margin === null) return null
  const amount = Math.abs(pod.margin).toFixed(1)
  return pod.leading ? `${amount} ahead of 2nd` : `${amount} behind 1st`
}

function minutes(value: number | null): string {
  return value === null ? '–' : String(Math.round(value))
}

function Pod({ pod }: { pod: PodCard }) {
  const contest = contestLabel(pod.contest_name)
  const name = pod.entry_name ?? contest
  const id = `pod-${pod.contest_id}`
  const status = pod.leading === null ? 'No standings' : pod.leading ? 'Leading' : 'Trailing'
  const statusClass =
    pod.leading === null ? '' : pod.leading ? ' status-safe' : ' status-within_reach'
  const standing = standingText(pod)
  const margin = marginText(pod)

  return (
    <article className={`league-card pod-card${statusClass}`} aria-labelledby={id}>
      <div className="league-card-header">
        <a id={id} href={pod.link} target="_blank" rel="noopener noreferrer">
          {name}
        </a>
        <span className="league-status">{status}</span>
      </div>
      {pod.entry_name && <p className="playoff-muted pod-contest">{contest}</p>}
      {standing && (
        <p className="pod-standing">
          {standing}
          {margin && (
            <span className={pod.leading ? 'positive' : 'negative'}>{` · ${margin}`}</span>
          )}
        </p>
      )}
      {pod.minutes_remaining !== null && pod.max_minutes_remaining !== null && (
        <p className="playoff-muted pod-minutes">
          {`${minutes(pod.minutes_remaining)} of ${minutes(pod.max_minutes_remaining)} PMR left`}
        </p>
      )}
      {pod.teams.length > 0 && (
        <table className="lb-table pod-teams" aria-label={`${name} standings`}>
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Team</th>
              <th scope="col">Pts</th>
              <th scope="col">PMR</th>
            </tr>
          </thead>
          <tbody>
            {pod.teams.map((team) => (
              <tr
                key={`${team.rank}-${team.username}`}
                className={team.mine ? 'lb-mine' : undefined}
              >
                <td>{team.rank}</td>
                <th scope="row">{team.mine ? 'You' : team.username}</th>
                <td>{team.points.toFixed(2)}</td>
                <td>{minutes(team.minutes_remaining)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </article>
  )
}

function summary(board: RoundBoard): string {
  const pods = board.pods.length
  const podsLabel = pods === 1 ? '1 pod' : `${pods} pods`
  const live = board.pods.filter((pod) => pod.leading !== null)
  if (live.length === 0) return `${podsLabel}. No live standings yet: sync from DraftKings.`
  const leading = live.filter((pod) => pod.leading).length
  const saved = board.fetched_at ? ` Saved standings from ${savedAt(board.fetched_at)}.` : ''
  return `Leading ${leading} of ${podsLabel}.${saved}`
}

function RoundSection({ round, board }: Props) {
  if (board === null || board.pods.length === 0) return null
  const heading = `round-${round}-heading`
  return (
    <section className="lb-section lb-round" aria-labelledby={heading}>
      <h3 id={heading}>{`Round ${round}`}</h3>
      <p className="playoff-muted">{summary(board)}</p>
      <div className="lb-cards">
        {board.pods.map((pod) => (
          <Pod key={pod.contest_id} pod={pod} />
        ))}
      </div>
    </section>
  )
}

export default RoundSection
