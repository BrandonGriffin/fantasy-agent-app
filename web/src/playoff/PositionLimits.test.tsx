import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { beforeEach, describe, expect, it } from 'vitest'
import {
  DEFAULT_LIMITS,
  LIMITS_KEY,
  limitsCheck,
  loadLimits,
  type PlatformLimits,
  withLimit,
} from './limits'
import PositionLimits from './PositionLimits'

function Editor() {
  const [limits, setLimits] = useState<PlatformLimits>(DEFAULT_LIMITS)
  return <PositionLimits limits={limits} onChange={setLimits} />
}

describe('position limits', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('defaults to the DraftKings build and a ten-round Underdog one', () => {
    expect(loadLimits()).toEqual(DEFAULT_LIMITS)
    expect(DEFAULT_LIMITS.DraftKings.RB).toEqual({ min: 3, max: 4 })
  })

  it('keeps saved limits and replaces broken ones with the defaults', () => {
    localStorage.setItem(
      LIMITS_KEY,
      JSON.stringify({ DraftKings: { QB: { min: 1, max: 3 }, TE: { min: 3, max: 1 } } }),
    )

    const limits = loadLimits()

    expect(limits.DraftKings.QB).toEqual({ min: 1, max: 3 })
    expect(limits.DraftKings.TE).toEqual(DEFAULT_LIMITS.DraftKings.TE)
    expect(limits.Underdog).toEqual(DEFAULT_LIMITS.Underdog)
  })

  it('moves the other bound so min never passes max', () => {
    const limits = DEFAULT_LIMITS.DraftKings

    expect(withLimit(limits, 'QB', 'min', 3).QB).toEqual({ min: 3, max: 3 })
    expect(withLimit(limits, 'RB', 'max', 2).RB).toEqual({ min: 2, max: 2 })
  })

  it('warns when the limits cannot fit a draft', () => {
    expect(limitsCheck(DEFAULT_LIMITS.DraftKings, 12)).toBeNull()
    expect(limitsCheck(withLimit(DEFAULT_LIMITS.DraftKings, 'WR', 'min', 6), 12)).toMatch(
      /Mins add up to 13/,
    )
    expect(limitsCheck(withLimit(DEFAULT_LIMITS.DraftKings, 'WR', 'max', 4), 12)).toBeNull()
    expect(
      limitsCheck(
        withLimit(withLimit(DEFAULT_LIMITS.DraftKings, 'WR', 'max', 4), 'RB', 'max', 3),
        12,
      ),
    ).toMatch(/capped for the last 1/)
  })

  it('edits a limit and resets to the defaults', () => {
    render(<Editor />)

    fireEvent.change(screen.getByLabelText('DraftKings QB max'), { target: { value: '3' } })
    expect(screen.getByLabelText('DraftKings QB max')).toHaveValue('3')

    fireEvent.click(screen.getByRole('button', { name: 'Reset to defaults' }))
    expect(screen.getByLabelText('DraftKings QB max')).toHaveValue('2')
  })
})
