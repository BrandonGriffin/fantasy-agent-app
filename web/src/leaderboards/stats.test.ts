import { describe, expect, it } from 'vitest'
import { card, weeks } from './fixtures'
import {
  expectedByWeek,
  form,
  formatOdds,
  lastWeekChange,
  oddsChangeOver,
  onesToWatch,
  ordinal,
  sheetRows,
  shortName,
  sortCards,
  summarize,
  formatMoney,
  tournaments,
} from './stats'

describe('leaderboard stats', () => {
  it('shortens DraftKings contest names', () => {
    expect(shortName('NFL Best Ball $20M Millionaire [$3M to 1st] (Tournament)')).toBe(
      '$20M Millionaire [$3M to 1st]',
    )
    expect(shortName('NFL Best Ball $100K Minicamp (Early Bird Tournament)')).toBe(
      '$100K Minicamp (Early Bird)',
    )
  })

  it('measures form over the lookback against the cutoff, the league and my season', () => {
    const league = card({
      weeks: weeks([100, 120, 140, 160], [110, 100, 110, 130], [100, 100, 120, 140]),
    })

    expect(form(league, 2)).toEqual({
      weeks: 2,
      gainedOnCutoff: 60,
      vsLeaguePerWeek: 20,
      vsSeasonPerWeek: 20,
    })
    expect(form(league, 8)?.weeks).toBe(4)
    expect(form(card({ weeks: [] }), 4)).toBeNull()
  })

  it('leaves out the gain on the cutoff when a week has no cutoff score', () => {
    const league = card({ weeks: weeks([100, 120], [110, Number.NaN], [100, 100]) })
    league.weeks[1].cutoff_points = null

    expect(form(league, 2)?.gainedOnCutoff).toBeNull()
  })

  it('changes in odds over a lookback and over the last week', () => {
    const history = [
      { week: 8, odds: 0.5 },
      { week: 9, odds: 0.4 },
      { week: 10, odds: 0.2 },
      { week: 11, odds: 0.6 },
    ]

    expect(oddsChangeOver(history, 2)).toEqual({ change: 0.19999999999999996, weeks: 2 })
    expect(oddsChangeOver(history, 8)).toEqual({ change: 0.09999999999999998, weeks: 3 })
    expect(lastWeekChange(history)?.week).toBe(11)
    expect(lastWeekChange([{ week: 9, odds: 0.1 }])).toBeNull()
  })

  it('sorts by each mode', () => {
    const a = card({
      league_id: 1,
      points: 1400,
      advance_odds: 0.9,
      margin: 50,
      weeks: weeks([200], [100], [100], [1]),
    })
    const b = card({
      league_id: 2,
      points: 1550,
      advance_odds: 0.2,
      margin: -2,
      weeks: weeks([100], [90], [100], [8]),
    })
    const c = card({
      league_id: 3,
      points: 1500,
      advance_odds: 0.2,
      margin: -40,
      odds_history: [
        { week: 10, odds: 0.9 },
        { week: 11, odds: 0.2 },
      ],
      weeks: weeks([150], [180], [100], [4]),
    })
    const ids = (mode: Parameters<typeof sortCards>[1]) =>
      sortCards([a, b, c], mode, 4).map((league) => league.league_id)

    expect(ids('odds')).toEqual([1, 2, 3])
    expect(ids('points')).toEqual([2, 3, 1])
    expect(ids('movers')).toEqual([3, 1, 2])
    expect(ids('gaining')).toEqual([1, 2, 3])
    expect(ids('risers')).toEqual([1, 3, 2])
    expect(ids('scorers')).toEqual([1, 3, 2])
    expect(ids('tight')).toEqual([2, 3, 1])
  })

  it('summarizes places, statuses, expected advancers and top scores', () => {
    const summary = summarize([
      card({
        rank: 1,
        status: 'safe',
        advance_odds: 0.9,
        top_score: 1600,
        second_score: 1500,
        prize_won: 20,
      }),
      card({ rank: 3, status: 'out', advance_odds: 0.1, top_score: 1400, second_score: 1300 }),
      card({
        rank: 1,
        league_size: 6,
        advancing_spots: 1,
        status: 'safe',
        top_score: 2000,
        prize_won: 5.5,
      }),
    ])

    expect(summary.leagues).toBe(3)
    expect(summary.advancing).toBe(2)
    expect(summary.expected).toBeCloseTo(1.3)
    expect(summary.expectedChange).toBeCloseTo(0.3)
    expect(summary.wonLatestWeek).toBe(3)
    expect(summary.winning).toBe(25.5)
    expect(summary.winningLeagues).toBe(2)
    expect(summary.statusCounts).toEqual({ safe: 2, at_risk: 0, within_reach: 0, out: 1 })
    expect(summary.placeCounts.slice(0, 3)).toEqual([2, 0, 1])
    expect(summary.scoreStats).toEqual([
      { max: 1600, average: 1500, low: 1400 },
      { max: 1500, average: 1400, low: 1300 },
    ])
  })

  it('formats prizes as whole dollars unless there are cents', () => {
    expect(formatMoney(3689)).toBe('$3,689')
    expect(formatMoney(2.5)).toBe('$2.50')
    expect(formatMoney(0)).toBe('$0')
    expect(formatMoney(0.1 + 0.2 + 2.7)).toBe('$3')
  })

  it('adds up expected advancers week by week', () => {
    expect(expectedByWeek([card(), card()])).toEqual([
      { week: 9, expected: 0.2 },
      { week: 10, expected: 0.4 },
      { week: 11, expected: 0.6 },
    ])
  })

  it('watches leagues outside the cut that are gaining with odds that matter', () => {
    const gaining = card({ league_id: 1 })
    const advancing = card({ league_id: 2, rank: 1 })
    const longShot = card({ league_id: 3, advance_odds: 0.01 })
    const fading = card({ league_id: 4, weeks: weeks([90], [140], [100]) })

    expect(
      onesToWatch([gaining, advancing, longShot, fading], 4).map((row) => row.card.league_id),
    ).toEqual([1])
  })

  it('counts entries and advancing teams per tournament', () => {
    expect(
      tournaments([
        card({ contest_name: 'B', rank: 1 }),
        card({ contest_name: 'A' }),
        card({ contest_name: 'B' }),
      ]),
    ).toEqual([
      { name: 'B', label: 'B', position: null, entries: 2, advancing: 1 },
      { name: 'A', label: 'A', position: null, entries: 1, advancing: 0 },
    ])
  })

  it('puts tournaments in my order, with unlisted ones after', () => {
    const names = [
      'NFL Best Ball $20M Millionaire [$3M to 1st] (Tournament)',
      'NFL Best Ball Something New (Tournament)',
      'NFL Best Ball $3M King of the Desert Double Qualifier #7-8 (Tournament)',
      'NFL Best Ball $50K Play-Action II [20 Entry Max] (Tournament)',
      'NFL Best Ball $1M Play Action [20 Entry Max] (Tournament)',
      'NFL Best Ball $500K Pocket Cup Mega Qualifier #1-5 (Tournament)',
      'NFL Best Ball $100K Minicamp [20 Entry Max] (Early Bird Tournament)',
    ]

    expect(
      tournaments(names.map((contest_name) => card({ contest_name }))).map((group) => group.label),
    ).toEqual([
      '$100K Minicamp',
      '$500K PCMQ #1-5',
      '$3M KoD #7-8',
      '$50K Play-Action 2',
      '$1M Play-Action',
      '$20M Millionaire',
      'Something New',
    ])
  })

  it('formats odds and places', () => {
    expect([formatOdds(0.004), formatOdds(0.996), formatOdds(0.37)]).toEqual(['<1%', '>99%', '37%'])
    expect([1, 2, 3, 4, 11, 12, 21].map(ordinal)).toEqual([
      '1st',
      '2nd',
      '3rd',
      '4th',
      '11th',
      '12th',
      '21st',
    ])
  })

  it('puts each tournament on its Advancement info row, Underdog names included', () => {
    const groups = tournaments([
      card({ contest_name: 'NFL Best Ball $20M Millionaire (Tournament)', rank: 1 }),
      card({ contest_name: 'NFL Best Ball $20M Millionaire [150 Max] (Tournament)', rank: 2 }),
    ])
    const underdog = ['The UDFA', 'The Puppy 2', 'The Little Board'].map((name, index) => ({
      name,
      round_title: 'Qualifiers',
      status: 'live',
      advancing_spots: 2,
      entries: 5,
      captured: 5,
      advancing_source: 'payouts' as const,
      advancing: index + 1,
      payouts: 0,
      payout_per_team: null,
    }))

    const partial = {
      ...underdog[0],
      name: 'The Puppy',
      advancing_source: 'teams' as const,
      captured: 1,
      advancing: 1,
    }

    const rows = sheetRows(groups, [...underdog, partial])
    const advancing = (label: string) => rows.find((row) => row.label === label)?.advancing

    expect(advancing('$20M Millionaire')).toBe(2)
    expect(advancing('UDFA')).toBe(1)
    expect(advancing('Puppy 2')).toBe(2)
    expect(advancing('The Little Board')).toBe(3)
    expect(advancing('Frenchie Eliminator')).toBe(0)
    expect(advancing('Puppy')).toBe(1)
    expect(advancing('Pomeranian')).toBeNull()
  })
})
