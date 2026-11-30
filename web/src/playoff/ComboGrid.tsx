import { useMemo, type CSSProperties } from 'react'
import type { ComboCount } from './types'

export type MatchupOdds = (main: string, secondary: string) => number | undefined

interface ComboGridProps {
  title: string
  mains: readonly string[]
  secondaries: readonly string[]
  combos: readonly ComboCount[]
  matchupOdds?: MatchupOdds
  stack?: readonly string[]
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

function oddsText(odds: number | undefined): string {
  if (odds === undefined || odds === 0) return ''
  if (odds > 0 && odds < 0.005) return ', <1% Super Bowl'
  return `, ${Math.round(odds * 100)}% Super Bowl`
}

function describe(
  main: string,
  secondary: string,
  rosters: number,
  ideal: number,
  odds: number | undefined,
): string {
  const pair = `${main} QB with ${secondary}`
  if (rosters === 0) return `${pair}: gap${oddsText(odds)}`
  const count = `${rosters} ${rosters === 1 ? 'roster' : 'rosters'}`
  const both = ideal > 0 ? `, ${ideal} with both QBs` : ''
  return `${pair}: ${count}${both}${oddsText(odds)}`
}

const NO_STACK: readonly string[] = []

function ComboGrid({
  title,
  mains,
  secondaries,
  combos,
  matchupOdds,
  stack = NO_STACK,
}: ComboGridProps) {
  const counts = useMemo(
    () => new Map(combos.map((combo) => [comboKey(combo.main, combo.secondary), combo])),
    [combos],
  )
  const likeliest = Math.max(
    0,
    ...mains.flatMap((main) => secondaries.map((secondary) => matchupOdds?.(main, secondary) ?? 0)),
  )
  const stackClass = (team: string) => (stack.includes(team) ? 'combo-stack' : undefined)

  return (
    <div className="combo-grid-scroll">
      <table className="combo-grid" aria-label={title}>
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">QB</th>
            {secondaries.map((secondary) => (
              <th key={secondary} scope="col" className={stackClass(secondary)}>
                {secondary}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {mains.map((main) => (
            <tr key={main}>
              <th scope="row" className={stackClass(main)}>
                {main}
              </th>
              {secondaries.map((secondary) => {
                const combo = counts.get(comboKey(main, secondary))
                const rosters = combo?.rosters ?? 0
                const ideal = combo?.ideal ?? 0
                const odds = matchupOdds?.(main, secondary)
                const label = describe(main, secondary, rosters, ideal, odds)
                const style =
                  rosters === 0 && likeliest > 0
                    ? ({ '--gap-strength': (odds ?? 0) / likeliest } as CSSProperties)
                    : undefined
                return (
                  <td
                    key={secondary}
                    className={`combo-cell ${level(rosters)}`}
                    style={style}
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
