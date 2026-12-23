import { describe, expect, it } from 'vitest'
import { topReason } from './topReasons'
import type { PairImpact, PlayerSim, ScoreParts, Suggestion } from './types'

const PARTS: ScoreParts = {
  value: 0.5,
  combo: 0,
  open_pair: 0,
  wild_card: 0,
  points: 0.5,
  pod: 0.5,
  upside: 0,
  bye_factor: 1,
  wait_factor: 1,
  overlap_factor: 1,
}

const SIMULATION: PlayerSim = {
  points: 31.2,
  tail_points: 38.4,
  counted: 0.5,
  games: 2,
  per_game: 15,
  season_games: 11,
  injury_status: null,
  pod_win: 0.7,
}

const STACK: PairImpact = {
  main: 'KC',
  secondary: 'PHI',
  rosters: 0,
  need_before: 2,
  need_after: 1,
  ideal: false,
  value: 0.2,
  super_bowl_odds: 0.1,
}

const CONTEXT = { laterPick: '21', advancing: 1 }

function suggestion(parts: Partial<ScoreParts> = {}, rest: Partial<Suggestion> = {}): Suggestion {
  return {
    name: 'Player',
    position: 'WR',
    nfl_team: 'KC',
    adp: 18.7,
    value: 0.5,
    can_wait: false,
    availability: 0.3,
    ownership: null,
    exposure: 0,
    field_ownership: null,
    on_bye: false,
    wild_card_gain: 0,
    capped: null,
    simulation: SIMULATION,
    score: 1,
    impacts: [],
    parts: { ...PARTS, ...parts },
    ...rest,
  }
}

function reasonFor(player: Suggestion, others = [suggestion(), suggestion()], context = CONTEXT) {
  return topReason(player, [player, ...others], context)
}

describe('topReason', () => {
  it('names the two terms furthest above the other suggestions, biggest first', () => {
    const player = suggestion({ value: 0.8, points: 0.7, pod: 1 })

    expect(reasonFor(player)).toBe('Best pod win chance (70%). Best player left by ADP.')
  })

  it('only says best when nobody beats him', () => {
    const player = suggestion({ value: 0.8 })
    const others = [suggestion({ value: 1 }), suggestion({ value: 0.1 })]

    expect(reasonFor(player, others)).toBe('Strong by ADP (18.7).')
  })

  it('names only the bigger of points and upside, leaving room for another reason', () => {
    const player = suggestion({ points: 1, upside: 0.4, value: 0.7 })

    expect(reasonFor(player)).toBe(
      'Adds the most points to your lineup (+31). Best player left by ADP.',
    )
  })

  it('does not credit ADP to a player without one', () => {
    const text = 'High value on your sheet, but he has no ADP to back it up.'

    expect(reasonFor(suggestion({ value: 1 }, { adp: 0 }))).toBe(text)
    expect(reasonFor(suggestion({ value: 1 }, { adp: null }))).toBe(text)
  })

  it('uses the number advancing for the pod chance', () => {
    const player = suggestion({ pod: 1 })

    expect(reasonFor(player, undefined, { ...CONTEXT, advancing: 2 })).toBe(
      'Best chance to finish top 2 in your pod (70%).',
    )
  })

  it('compares upside with the average playoffs', () => {
    expect(reasonFor(suggestion({ upside: 0.4 }))).toBe(
      'Most upside: +38 points in your best playoffs, +31 on average.',
    )
  })

  it.each([
    [STACK, 'Builds your KC–PHI stack (1 more to finish it).'],
    [{ ...STACK, need_after: 0 }, "Completes a KC–PHI stack you don't have yet."],
    [{ ...STACK, need_after: 0, rosters: 2 }, 'Completes a KC–PHI stack.'],
    [{ ...STACK, need_after: 0, ideal: true }, 'Gives you both QBs in your KC–PHI stack.'],
  ])('describes a stack by what he does for it', (impact, text) => {
    expect(reasonFor(suggestion({ combo: 1 }, { impacts: [impact] }))).toBe(text)
  })

  it('names the new stack when starting one is what counted', () => {
    const opened = { ...STACK, main: 'CAR', secondary: 'CIN', open: true, value: 0.1 }
    const player = suggestion({ combo: 0.1, open_pair: 0.3 }, { impacts: [STACK, opened] })

    expect(reasonFor(player)).toBe("Starts a CAR–CIN stack you don't have yet.")
  })

  it('ends with whatever held him back most', () => {
    const player = suggestion(
      { pod: 1, wait_factor: 0.8, overlap_factor: 0.7 },
      { availability: 0.4 },
    )

    expect(reasonFor(player)).toBe(
      'Best pod win chance (70%). Held back because your other drafts already lean on KC.',
    )
    expect(reasonFor(suggestion({ pod: 1, wait_factor: 0.78 }, { availability: 0.44 }))).toBe(
      "Best pod win chance (70%). Held back because he's 44% likely to still be there at pick 21.",
    )
  })

  it('names the team his would probably play in round 1', () => {
    const player = suggestion(
      { pod: 1, clash_factor: 0.4 },
      { clashes: [{ team: 'BUF', wild_card: 0.8, divisional: 0 }] },
    )

    expect(reasonFor(player)).toBe(
      'Best pod win chance (70%). Held back because KC is 80% likely to play your BUF in round 1.',
    )
  })

  it('names the bye team his would sit out round 1 with', () => {
    const player = suggestion(
      { pod: 1, second_bye_factor: 0.4 },
      { second_bye: { team: 'SF', odds: 0.8 } },
    )

    expect(reasonFor(player)).toBe(
      'Best pod win chance (70%). Held back because KC and your SF are 80% likely to both have a bye.',
    )
  })

  it('says when he probably will not last', () => {
    expect(reasonFor(suggestion({ pod: 1 }, { availability: 0.03 }))).toBe(
      'Best pod win chance (70%). Probably gone by your next pick (3% likely to be there).',
    )
  })

  it('leaves capped players out of the comparison', () => {
    const player = suggestion({ value: 0.8 })
    const capped = suggestion({ value: 1 }, { capped: 'Already 2 QB (max 2)' })

    expect(reasonFor(player, [suggestion(), capped])).toBe('Best player left by ADP.')
  })

  it('says so when nothing stands out', () => {
    expect(reasonFor(suggestion())).toBe('Solid all around, with no single standout.')
  })

  it('gives no reason without the score parts', () => {
    expect(reasonFor(suggestion({}, { parts: undefined }))).toBeNull()
  })
})
