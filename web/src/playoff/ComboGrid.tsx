import { useMemo } from 'react'
import type { ComboCount } from './types'

interface ComboGridProps {
  title: string
  mains: readonly string[]
  secondaries: readonly string[]
  combos: readonly ComboCount[]
}

function comboKey(main: string, secondary: string): string {
  return `${main}-${secondary}`
}

function level(rosters: number): string {
  if (rosters === 0) return 'combo-gap'
  if (rosters === 1) return 'combo-low'
  if (rosters <= 3) return 'combo-mid'
  return 'combo-high'
}

function describe(main: string, secondary: string, rosters: number, ideal: number): string {
  const pair = `${main} QB with ${secondary}`
  if (rosters === 0) return `${pair}: gap`
  const count = `${rosters} ${rosters === 1 ? 'roster' : 'rosters'}`
  return ideal > 0 ? `${pair}: ${count}, ${ideal} with both QBs` : `${pair}: ${count}`
}

function ComboGrid({ title, mains, secondaries, combos }: ComboGridProps) {
  const counts = useMemo(
    () => new Map(combos.map((combo) => [comboKey(combo.main, combo.secondary), combo])),
    [combos],
  )

  return (
    <div className="combo-grid-scroll">
      <table className="combo-grid" aria-label={title}>
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">QB</th>
            {secondaries.map((secondary) => (
              <th key={secondary} scope="col">
                {secondary}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {mains.map((main) => (
            <tr key={main}>
              <th scope="row">{main}</th>
              {secondaries.map((secondary) => {
                const combo = counts.get(comboKey(main, secondary))
                const rosters = combo?.rosters ?? 0
                const ideal = combo?.ideal ?? 0
                const label = describe(main, secondary, rosters, ideal)
                return (
                  <td
                    key={secondary}
                    className={`combo-cell ${level(rosters)}`}
                    aria-label={label}
                    title={label}
                  >
                    {rosters > 0 && rosters}
                    {ideal > 0 && <sup className="combo-ideal">★{ideal}</sup>}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default ComboGrid
