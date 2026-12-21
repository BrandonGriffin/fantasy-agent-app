import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import SitePrices from './SitePrices'
import type { PlayerPrice, SitePrices as Prices } from './types'

function player(name: string, position: string, edge: number, capped = false): PlayerPrice {
  return {
    name,
    position,
    nfl_team: 'KC',
    dk_adp: 42.1,
    ud_adp: 46.8,
    dk_share: 0.585,
    ud_share: 0.78,
    edge,
    dk_exposure: 0,
    ud_exposure: 1 / 6,
    capped,
  }
}

const PRICES: Prices = {
  fetched_at: '2026-12-20T20:00:00Z',
  players: [
    player('Late Tight End', 'TE', 0.2, true),
    player('Cheap Receiver', 'WR', 0.146),
    player('Even Back', 'RB', 0),
    player('Pricey Tight End', 'TE', -0.182),
  ],
  teams: [
    { nfl_team: 'NYG', players: 1, edge: 0.146, dk_per_roster: 0.4, ud_per_roster: 0.3 },
    { nfl_team: 'SEA', players: 3, edge: -0.032, dk_per_roster: 0.9, ud_per_roster: 0.2 },
  ],
  position_gaps: { QB: 0.053, RB: 0.009, TE: 0.234, WR: 0.049 },
  dk_rosters: 9,
  ud_rosters: 6,
}

function stubPrices() {
  const fetch = vi.fn(async (_input: string) => Response.json(PRICES))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

describe('SitePrices', () => {
  it('lists who is cheaper on each site, leaving out last-round ADPs', async () => {
    const fetch = stubPrices()

    render(<SitePrices />)

    const underdog = await screen.findByRole('table', { name: 'Cheaper on Underdog' })
    const draftkings = screen.getByRole('table', { name: 'Cheaper on DraftKings' })
    expect(fetch.mock.calls[0][0]).toBe('/best-ball/playoff/prices')
    const [, cheap] = within(underdog).getAllByRole('row')
    expect(cheap).toHaveTextContent('Cheap Receiver WR KC42.1 (R8)46.8 (R8)+14.6%0% / 17%')
    expect(within(underdog).queryByText(/Late Tight End/)).not.toBeInTheDocument()
    expect(within(draftkings).getByText(/Pricey Tight End/)).toBeInTheDocument()
    expect(screen.queryByText(/Even Back/)).not.toBeInTheDocument()
    expect(screen.getByText(/TE \+23\.4%/)).toBeInTheDocument()
    expect(screen.getByText(/your 9 DraftKings and 6 Underdog rosters/)).toBeInTheDocument()
  })

  it('shows last-round ADPs on request and filters by position', async () => {
    stubPrices()

    render(<SitePrices />)
    const underdog = await screen.findByRole('table', { name: 'Cheaper on Underdog' })
    fireEvent.click(screen.getByLabelText('Show last-round ADPs'))
    fireEvent.click(screen.getByRole('button', { name: 'TE' }))

    expect(within(underdog).getByText(/often undrafted/)).toBeInTheDocument()
    expect(within(underdog).queryByText(/Cheap Receiver/)).not.toBeInTheDocument()
  })

  it('ranks teams with the site each is cheaper on', async () => {
    stubPrices()

    render(<SitePrices />)

    const teams = await screen.findByRole('table', { name: 'Teams' })
    const [, nyg, sea] = within(teams).getAllByRole('row')
    expect(nyg).toHaveTextContent('NYG1+14.6%UD0.4 / 0.3')
    expect(sea).toHaveTextContent('SEA3−3.2%DK0.9 / 0.2')
  })
})
