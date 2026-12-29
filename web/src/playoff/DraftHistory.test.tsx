import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import DraftHistory from './DraftHistory'
import type { DraftHistory as History, DraftHistoryEntry } from './types'

const ENTRY: DraftHistoryEntry = {
  contest_key: '100000102',
  platform: 'DraftKings',
  league_name: 'Play-Action',
  entry_fee_cents: 300,
  draft_date: '2026-12-03',
  state: 'Completed',
  picks: 12,
  rounds: 12,
  advancing: 1,
  pod_size: 6,
  pod_win: 0.252,
  drafted: 0.231,
  drafted_at: '2026-12-03',
  wild_card_players: 11.3,
  pod_wild_card_players: 8.1,
  score: null,
  later: [],
  pod: [
    {
      slot: 1,
      drafter: 'fixture-me',
      mine: true,
      pod_win: 0.252,
      wild_card_players: 11.3,
      points: null,
      players_left: null,
      picks: [
        {
          overall: 1,
          name: 'Josh Allen',
          position: 'QB',
          nfl_team: 'BUF',
          simulated: false,
          points: null,
        },
        {
          overall: 12,
          name: 'Khalil Shakir',
          position: 'WR',
          nfl_team: 'BUF',
          simulated: true,
          points: null,
        },
      ],
    },
    {
      slot: 2,
      drafter: 'user01',
      mine: false,
      pod_win: 0.15,
      wild_card_players: 8.1,
      points: null,
      players_left: null,
      picks: [
        {
          overall: 2,
          name: 'Jalen Hurts',
          position: 'QB',
          nfl_team: 'PHI',
          simulated: false,
          points: null,
        },
      ],
    },
  ],
}

const HISTORY: History = {
  drafts: [
    ENTRY,
    {
      ...ENTRY,
      contest_key: '100000101',
      league_name: 'Nickel',
      entry_fee_cents: 500,
      draft_date: '2026-11-30',
      state: 'Live',
      picks: 10,
      pod_win: 0.047,
      drafted: null,
      drafted_at: null,
      wild_card_players: 6.7,
      pod_wild_card_players: 8.6,
    },
    {
      ...ENTRY,
      contest_key: '100000100',
      league_name: 'Unloaded',
      draft_date: '2026-11-29',
      state: null,
      pod_size: 0,
      pod_win: null,
      drafted: null,
      drafted_at: null,
      wild_card_players: null,
      pod_wild_card_players: null,
      pod: [],
    },
  ],
  simulation_runs: 2000,
  stats_through_week: 13,
}

function stubHistory(respond: () => Promise<Response>) {
  const fetch = vi.fn(respond)
  vi.stubGlobal('fetch', fetch)
  return fetch
}

describe('DraftHistory', () => {
  it('lists your drafts with their pod win chances', async () => {
    const fetch = stubHistory(async () => Response.json(HISTORY))

    render(<DraftHistory />)

    const table = await screen.findByRole('table', { name: 'Draft history' })
    const [, done, live, unloaded] = within(table).getAllByRole('row')
    expect(done).toHaveTextContent('12/3/2026DKPlay-Action$3.00Done23.1%25.2% (+2.1)11.3 / 8.1')
    expect(live).toHaveTextContent('11/30/2026DKNickel$5.0010/12–4.7%6.7 / 8.6')
    expect(unloaded).toHaveTextContent('11/29/2026DKUnloaded$3.00Done–––')
    expect(
      screen.getByText(/expected to advance 0\.30; an even share would be 0\.33/),
    ).toBeInTheDocument()
    expect(screen.getByText(/2,000 simulated playoffs/)).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith('/best-ball/playoff/history', undefined)
  })

  it('sorts by a column, and flips the order on a second click', async () => {
    stubHistory(async () => Response.json(HISTORY))

    render(<DraftHistory />)
    const table = await screen.findByRole('table', { name: 'Draft history' })
    fireEvent.click(within(table).getByRole('button', { name: 'Advance now' }))

    const leagues = () =>
      within(table)
        .getAllByRole('rowheader')
        .map((cell) => cell.textContent)
    expect(leagues()).toEqual(['Play-Action', 'Nickel', 'Unloaded'])
    expect(within(table).getByRole('columnheader', { name: /Advance now/ })).toHaveAttribute(
      'aria-sort',
      'descending',
    )

    fireEvent.click(within(table).getByRole('button', { name: /Advance now/ }))
    expect(leagues()).toEqual(['Nickel', 'Play-Action', 'Unloaded'])

    fireEvent.click(within(table).getByRole('button', { name: 'League' }))
    expect(leagues()).toEqual(['Nickel', 'Play-Action', 'Unloaded'])
  })

  it('opens a league to show every roster in its pod', async () => {
    stubHistory(async () => Response.json(HISTORY))

    render(<DraftHistory />)
    const table = await screen.findByRole('table', { name: 'Draft history' })
    const league = within(table).getByRole('button', { name: 'Play-Action' })
    fireEvent.click(league)

    expect(league).toHaveAttribute('aria-expanded', 'true')
    const mine = screen.getByRole('region', { name: 'Slot 1' })
    expect(mine).toHaveTextContent('Slot 1: You')
    expect(mine).toHaveTextContent('Advance 25.2% · 11.3 Wild Card players')
    expect(mine).toHaveTextContent('1.01 Josh Allen QB BUF')
    expect(mine).toHaveTextContent('2.06 Khalil Shakir WR BUF (simulated)')
    expect(screen.getByRole('region', { name: 'Slot 2' })).toHaveTextContent('Slot 2: user01')

    fireEvent.click(league)
    expect(screen.queryByRole('region', { name: 'Slot 1' })).not.toBeInTheDocument()
  })

  it('says to load a draft that has no pod yet', async () => {
    stubHistory(async () => Response.json(HISTORY))

    render(<DraftHistory />)
    const table = await screen.findByRole('table', { name: 'Draft history' })
    fireEvent.click(within(table).getByRole('button', { name: 'Unloaded' }))

    expect(screen.getByText(/No pod yet: load this draft/)).toBeInTheDocument()
  })

  it('recalculates on request', async () => {
    const fetch = stubHistory(async () => Response.json(HISTORY))

    render(<DraftHistory />)
    await screen.findByRole('table', { name: 'Draft history' })
    fireEvent.click(screen.getByRole('button', { name: 'Recalculate' }))

    await screen.findByRole('table', { name: 'Draft history' })
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('shows the API error', async () => {
    stubHistory(async () =>
      Response.json({ detail: 'could not read the playoff sheet' }, { status: 502 }),
    )

    render(<DraftHistory />)

    expect(await screen.findByRole('alert')).toHaveTextContent('could not read the playoff sheet')
  })

  it('shows an Underdog draft with its advancing spots in the even share', async () => {
    const underdog: DraftHistoryEntry = {
      ...ENTRY,
      contest_key: '0a1b2c3d-0000-4000-8000-00000000abcd',
      platform: 'Underdog',
      league_name: 'The Little Mitten',
      picks: 10,
      rounds: 10,
      advancing: 2,
      pod_win: 0.3,
      drafted: null,
      drafted_at: null,
      pod: [],
    }
    stubHistory(async () => Response.json({ ...HISTORY, drafts: [underdog] }))

    render(<DraftHistory />)

    const table = await screen.findByRole('table', { name: 'Draft history' })
    const [, row] = within(table).getAllByRole('row')
    expect(row).toHaveTextContent('12/3/2026UDThe Little Mitten$3.00Done–30.0%')
    expect(within(row).getByText(/30\.0%/)).toHaveClass('history-behind')
    expect(
      screen.getByText(/expected to advance 0\.30; an even share would be 0\.33/),
    ).toBeInTheDocument()
    fireEvent.click(within(table).getByRole('button', { name: 'The Little Mitten' }))
    expect(
      screen.getByText('No pod yet: paste its board in the draft helper with its draft link.'),
    ).toBeInTheDocument()
  })

  it('shows your score, place and players left once the round starts', async () => {
    const [mine, other] = ENTRY.pod
    const live: DraftHistoryEntry = {
      ...ENTRY,
      score: {
        round: 1,
        name: 'Wild Card',
        finished: false,
        points: 61.42,
        place: 2,
        margin: -5.3,
        players_left: 3,
      },
      pod: [
        {
          ...mine,
          points: 61.42,
          players_left: 3,
          picks: mine.picks.map((pick) => ({ ...pick, simulated: false, points: 24.1 })),
        },
        { ...other, points: 66.72, players_left: 0 },
      ],
    }
    stubHistory(async () => Response.json({ ...HISTORY, drafts: [live, HISTORY.drafts[1]] }))

    render(<DraftHistory />)

    const table = await screen.findByRole('table', { name: 'Draft history' })
    const [header, scored, unscored] = within(table).getAllByRole('row')
    expect(header).toHaveTextContent('Advance nowScoreWild Card players')
    expect(scored).toHaveTextContent('25.2% (+2.1)61.4 (2nd, 5.3 back, 3 left)11.3 / 8.1')
    expect(unscored).toHaveTextContent('4.7%–6.7 / 8.6')
    fireEvent.click(within(table).getByRole('button', { name: 'Play-Action' }))
    const slot = screen.getByRole('region', { name: 'Slot 1' })
    expect(slot).toHaveTextContent('Advance 25.2% · 61.4 points, 3 left to play')
    expect(slot).toHaveTextContent('1.01 Josh Allen QB BUF 24.1')
  })

  it('saves the next pod of a team that advanced, then follows that round', async () => {
    const score = {
      round: 1,
      name: 'Wild Card',
      finished: true,
      points: 120,
      place: 1,
      margin: 8,
      players_left: 0,
    }
    const won: DraftHistoryEntry = { ...ENTRY, pod_win: 1, score }
    const pod = ENTRY.pod.map((roster) => ({
      ...roster,
      drafter: null,
      wild_card_players: null,
      players_left: 7,
    }))
    const advanced: DraftHistoryEntry = {
      ...won,
      later: [
        {
          round: 2,
          name: 'Divisional',
          advancing: 1,
          pod_size: 5,
          pod_win: 0.31,
          score: null,
          pod,
        },
      ],
    }
    let saved = false
    const fetch = vi.fn(async (_url: string, init?: RequestInit) => {
      if (init?.method === 'POST') {
        saved = true
        return Response.json({ rosters: 5, included_yours: true, unmatched: [] })
      }
      return Response.json({ ...HISTORY, drafts: [saved ? advanced : won, HISTORY.drafts[1]] })
    })
    vi.stubGlobal('fetch', fetch)

    render(<DraftHistory />)
    fireEvent.click(await screen.findByRole('button', { name: 'Play-Action' }))
    const form = screen.getByRole('form', { name: "Add a later round's pod" })
    fireEvent.change(within(form).getByRole('textbox'), { target: { value: 'Josh Allen' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Save pod' }))

    const divisional = await screen.findByRole('region', { name: 'Divisional pod' })
    expect(divisional).toHaveTextContent('Team 2: Opponent')
    expect(screen.getByRole('status')).toHaveTextContent(
      'Saved a pod of 5 rosters. Your roster matched.',
    )
    expect(divisional).toHaveTextContent('7 playing')
    expect(screen.getByText('31.0%')).toHaveTextContent('31.0% Divisional')
    expect(
      screen.getByText(/Across 1 Divisional pod you're expected to advance 0\.31/),
    ).toBeVisible()
    const [url, init] = fetch.mock.calls[1]
    expect(url).toBe('/best-ball/playoff/history/100000102/rounds')
    expect(JSON.parse(String(init?.body))).toEqual({ round: 2, advancing: 1, text: 'Josh Allen' })
  })
})
