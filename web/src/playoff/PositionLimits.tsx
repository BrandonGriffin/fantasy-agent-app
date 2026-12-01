import {
  DEFAULT_LIMITS,
  type Limits,
  limitsCheck,
  type PlatformLimits,
  POSITIONS,
  ROUNDS,
  withLimit,
} from './limits'
import type { Platform } from './types'

const PLATFORMS: Platform[] = ['DraftKings', 'Underdog']

interface CountSelectProps {
  label: string
  value: number
  rounds: number
  onChange: (value: number) => void
}

function CountSelect({ label, value, rounds, onChange }: CountSelectProps) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(event) => onChange(Number(event.target.value))}
    >
      {Array.from({ length: rounds + 1 }, (_, count) => (
        <option key={count} value={count}>
          {count}
        </option>
      ))}
    </select>
  )
}

interface PlatformTableProps {
  platform: Platform
  limits: Limits
  onChange: (limits: Limits) => void
}

function PlatformTable({ platform, limits, onChange }: PlatformTableProps) {
  const rounds = ROUNDS[platform]
  const problem = limitsCheck(limits, rounds)

  return (
    <div className="position-limits-platform">
      <table className="odds-table" aria-label={`${platform} position limits`}>
        <caption>{`${platform}, ${rounds} rounds`}</caption>
        <thead>
          <tr>
            <th scope="col">Position</th>
            <th scope="col">Min</th>
            <th scope="col">Max</th>
          </tr>
        </thead>
        <tbody>
          {POSITIONS[platform].map((position) => (
            <tr key={position}>
              <th scope="row">{position}</th>
              <td>
                <CountSelect
                  label={`${platform} ${position} min`}
                  value={limits[position].min}
                  rounds={rounds}
                  onChange={(value) => onChange(withLimit(limits, position, 'min', value))}
                />
              </td>
              <td>
                <CountSelect
                  label={`${platform} ${position} max`}
                  value={limits[position].max}
                  rounds={rounds}
                  onChange={(value) => onChange(withLimit(limits, position, 'max', value))}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {problem && <p className="position-limits-warning">{problem}</p>}
    </div>
  )
}

interface PositionLimitsProps {
  limits: PlatformLimits
  onChange: (limits: PlatformLimits) => void
}

function PositionLimits({ limits, onChange }: PositionLimitsProps) {
  return (
    <section className="position-limits" aria-labelledby="position-limits-heading">
      <h3 id="position-limits-heading">Position limits</h3>
      <p className="playoff-muted">
        Suggestions grey out a player when his position is at its max, or when your picks left are
        only enough to reach the other positions&apos; mins. Greyed players are still available.
        Underdog lists receivers together as W/T.
      </p>
      <div className="position-limits-tables">
        {PLATFORMS.map((platform) => (
          <PlatformTable
            key={platform}
            platform={platform}
            limits={limits[platform]}
            onChange={(next) => onChange({ ...limits, [platform]: next })}
          />
        ))}
      </div>
      <button type="button" onClick={() => onChange(DEFAULT_LIMITS)}>
        Reset to defaults
      </button>
    </section>
  )
}

export default PositionLimits
