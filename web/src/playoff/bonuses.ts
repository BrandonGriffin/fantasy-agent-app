export interface Bonuses {
  completeBonus: number
  idealBonus: number
  wildCardBonus: number
  canWaitFactor: number
  byeOverCapFactor: number
  teammateFactor: number
  newTeamFactor: number
  overlapFactor: number
  clashFactor: number
  secondByeFactor: number
  trendWeight: number
}

export const DEFAULT_BONUSES: Bonuses = {
  completeBonus: 1,
  idealBonus: 0.5,
  wildCardBonus: 0.25,
  canWaitFactor: 0.5,
  byeOverCapFactor: 0.8,
  teammateFactor: 0.75,
  newTeamFactor: 0.5,
  overlapFactor: 0.5,
  clashFactor: 0.25,
  secondByeFactor: 0.25,
  trendWeight: 0.25,
}

interface BonusSlider {
  key: keyof Bonuses
  label: string
  max: number
  step: number
  factor: boolean // multiplies the score rather than adding to it
}

export const BONUS_SLIDERS: BonusSlider[] = [
  { key: 'completeBonus', label: 'Completing a combo', max: 3, step: 0.25, factor: false },
  { key: 'idealBonus', label: 'Second QB for a combo', max: 3, step: 0.25, factor: false },
  {
    key: 'wildCardBonus',
    label: 'Each Wild Card starter (bye teams set)',
    max: 1,
    step: 0.05,
    factor: false,
  },
  {
    key: 'canWaitFactor',
    label: 'Likely there at your next pick',
    max: 1,
    step: 0.05,
    factor: true,
  },
  {
    key: 'byeOverCapFactor',
    label: 'Bye-team player over the cap',
    max: 1,
    step: 0.05,
    factor: true,
  },
  {
    key: 'teammateFactor',
    label: 'Each player past 3 from one team',
    max: 1,
    step: 0.05,
    factor: true,
  },
  {
    key: 'newTeamFactor',
    label: 'Each team past 4',
    max: 1,
    step: 0.05,
    factor: true,
  },
  {
    key: 'overlapFactor',
    label: 'Super Bowls your other drafts already cover',
    max: 1,
    step: 0.05,
    factor: true,
  },
  {
    key: 'clashFactor',
    label: 'New team sure to play one of yours in round 1',
    max: 1,
    step: 0.05,
    factor: true,
  },
  {
    key: 'secondByeFactor',
    label: 'New team sure to have a bye along with yours',
    max: 1,
    step: 0.05,
    factor: true,
  },
  {
    key: 'trendWeight',
    label: 'ADP trend (risers up, fallers down)',
    max: 1,
    step: 0.05,
    factor: false,
  },
]

export function loadBonuses(saved: unknown): Bonuses {
  if (typeof saved !== 'object' || saved === null) return DEFAULT_BONUSES
  const values = saved as Record<string, unknown>
  return Object.fromEntries(
    BONUS_SLIDERS.map(({ key, max }) => {
      const value = values[key]
      const valid = typeof value === 'number' && value >= 0 && value <= max
      return [key, valid ? value : DEFAULT_BONUSES[key]]
    }),
  ) as unknown as Bonuses
}

export function bonusText(value: number, factor: boolean): string {
  return factor ? `× ${value.toFixed(2)}` : `+${value.toFixed(2)}`
}
