import type { Platform, PositionLimit } from './types'

export const LIMITS_KEY = 'playoff-position-limits'
export const RECEIVER = 'W/T'
export const POSITIONS: Record<Platform, readonly string[]> = {
  DraftKings: ['QB', 'RB', 'WR', 'TE'],
  Underdog: ['QB', 'RB', RECEIVER],
}
export type Limits = Record<string, PositionLimit>
export type PlatformLimits = Record<Platform, Limits>

export const ROUNDS: Record<Platform, number> = { DraftKings: 12, Underdog: 10 }

export const DEFAULT_LIMITS: PlatformLimits = {
  DraftKings: {
    QB: { min: 2, max: 2 },
    RB: { min: 3, max: 4 },
    WR: { min: 4, max: 5 },
    TE: { min: 2, max: 2 },
  },
  Underdog: {
    QB: { min: 2, max: 2 },
    RB: { min: 2, max: 3 },
    [RECEIVER]: { min: 4, max: 6 },
  },
}

function isLimit(value: unknown, rounds: number): value is PositionLimit {
  if (typeof value !== 'object' || value === null) return false
  const { min, max } = value as Record<string, unknown>
  return (
    Number.isInteger(min) &&
    Number.isInteger(max) &&
    (min as number) >= 0 &&
    (min as number) <= (max as number) &&
    (max as number) <= rounds
  )
}

function platformLimits(saved: unknown, platform: Platform): Limits {
  const defaults = DEFAULT_LIMITS[platform]
  if (typeof saved !== 'object' || saved === null) return defaults
  const byPosition = saved as Record<string, unknown>
  return Object.fromEntries(
    POSITIONS[platform].map((position) => {
      const limit = byPosition[position]
      return [position, isLimit(limit, ROUNDS[platform]) ? limit : defaults[position]]
    }),
  )
}

export function loadLimits(): PlatformLimits {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(LIMITS_KEY) ?? '{}')
    const byPlatform = typeof saved === 'object' && saved !== null ? saved : {}
    return {
      DraftKings: platformLimits((byPlatform as Record<string, unknown>).DraftKings, 'DraftKings'),
      Underdog: platformLimits((byPlatform as Record<string, unknown>).Underdog, 'Underdog'),
    }
  } catch {
    return DEFAULT_LIMITS
  }
}

export function saveLimits(limits: PlatformLimits) {
  try {
    localStorage.setItem(LIMITS_KEY, JSON.stringify(limits))
  } catch {
    // Storage can be unavailable (private windows); the limits just won't be remembered.
  }
}

export function withLimit(
  limits: Limits,
  position: string,
  bound: 'min' | 'max',
  value: number,
): Limits {
  const current = limits[position]
  const next =
    bound === 'min'
      ? { min: value, max: Math.max(current.max, value) }
      : { min: Math.min(current.min, value), max: value }
  return { ...limits, [position]: next }
}

export function limitsCheck(limits: Limits, rounds: number): string | null {
  const mins = Object.values(limits).reduce((sum, limit) => sum + limit.min, 0)
  const maxes = Object.values(limits).reduce((sum, limit) => sum + limit.max, 0)
  if (mins > rounds) {
    return `Mins add up to ${mins}, more than the ${rounds} picks in a draft, so some can't be met.`
  }
  if (maxes < rounds) {
    return `Maxes add up to ${maxes}, fewer than the ${rounds} picks, so every player is capped for the last ${rounds - maxes}.`
  }
  return null
}
