import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import DraftHistory from './DraftHistory'
import type { DraftHistory as History, DraftHistoryEntry } from './types'

const ENTRY: DraftHistoryEntry = {
  contest_key: '100000102',
  league_name: 'Play-Action',
  entry_fee_cents: 300,
  draft_date: '2026-12-03',
  state: 'Completed',
  picks: 12,
  rounds: 12,
  pod_size: 6,
  pod_win: 0.252,
  drafted: 0.231,
  drafted_at: '2026-12-03',
  wild_card_players: 11.3,
  pod_wild_card_players: 8.1,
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
    expect(done).toHaveTextContent('12/3/2026Play-Action$3.00Done23.1%25.2% (+2.1)11.3 / 8.1')
    expect(live).toHaveTextContent('11/30/2026Nickel$5.0010/12–4.7%6.7 / 8.6')
    expect(unloaded).toHaveTextContent('11/29/2026Unloaded$3.00Done–––')
    expect(
      screen.getByText(/expected to win 0\.30; an even share would be 0\.33/),
    ).toBeInTheDocument()
    expect(screen.getByText(/2,000 simulated playoffs/)).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith('/best-ball/playoff/history', undefined)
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
})
