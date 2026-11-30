import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PlayoffOdds from './PlayoffOdds'
import type { PlayoffOdds as Odds, TeamOdds } from './types'

function team(
  name: string,
  conference: 'AFC' | 'NFC',
  playoffs: number,
  bye = 0,
  super_bowl = 0,
): TeamOdds {
  return {
    team: name,
    conference,
    rating: 0,
    adjustment: 0,
    playoffs,
    division: playoffs / 2,
    bye,
    super_bowl,
    champion: super_bowl / 2,
  }
}

const ODDS: Odds = {
  fetched_at: '2026-12-01T18:00:00Z',
  season: 2026,
  runs: 10000,
  games_left: 94,
  adjustments: {},
  teams: [
    team('BUF', 'AFC', 1, 0.817, 0.398),
    team('PIT', 'AFC', 0.867, 0.001),
    team('LV', 'AFC', 0.097),
    team('NYJ', 'AFC', 0.003),
    team('SF', 'NFC', 1, 0.874, 0.444),
    team('CAR', 'NFC', 0.467),
    team('ATL', 'NFC', 0.05),
    team('ARI', 'NFC', 0),
  ],
  super_bowls: [{ afc: 'BUF', nfc: 'SF', odds: 0.176 }],
}

function stubOdds(respond: (url: string, init?: RequestInit) => Promise<Response>) {
  const fetch = vi.fn((input: string, init?: RequestInit) => respond(input, init))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

describe('PlayoffOdds', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('shows each conference with playoff, bye and Super Bowl odds', async () => {
    stubOdds(async () => Response.json(ODDS))

    render(<PlayoffOdds onUse={() => {}} />)

    const afc = await screen.findByRole('table', { name: 'AFC playoff odds' })
    const [header, buf, pit, , nyj] = within(afc).getAllByRole('row')
    expect(header).toHaveTextContent('TeamPlayoffsDivisionByeSuper BowlWin')
    expect(buf).toHaveTextContent('BUF100%50%82%40%20%')
    expect(pit).toHaveTextContent('<1%')
    expect(nyj).toHaveTextContent('NYJ<1%')
    expect(screen.getByRole('table', { name: 'NFC playoff odds' })).toHaveTextContent('SF')
    expect(screen.getByText(/94 games left/)).toBeInTheDocument()
  })

  it('pre-fills teams under 15% as missing the playoffs and teams over 50% as byes', async () => {
    stubOdds(async () => Response.json(ODDS))
    const onUse = vi.fn()

    render(<PlayoffOdds onUse={onUse} />)
    await screen.findByRole('table', { name: 'AFC playoff odds' })
    fireEvent.click(screen.getByRole('button', { name: 'Use odds' }))

    expect(onUse).toHaveBeenCalledWith({
      excluded: ['ARI', 'ATL', 'LV', 'NYJ'],
      byes: ['BUF', 'SF'],
    })
  })

  it('cannot use odds before they load', () => {
    stubOdds(() => new Promise(() => {}))

    render(<PlayoffOdds onUse={() => {}} />)

    expect(screen.getByRole('button', { name: 'Use odds' })).toBeDisabled()
    expect(screen.getByText('Loading playoff odds…')).toBeInTheDocument()
  })

  it('refreshes the odds from ESPN', async () => {
    const fetch = stubOdds(async (url) =>
      Response.json(url.endsWith('/refresh') ? { ...ODDS, games_left: 80 } : ODDS),
    )

    render(<PlayoffOdds onUse={() => {}} />)
    await screen.findByText(/94 games left/)
    fireEvent.click(screen.getByRole('button', { name: 'Refresh odds' }))

    expect(await screen.findByText(/80 games left/)).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith('/best-ball/playoff/odds/refresh', { method: 'POST' })
  })

  it('shows why the odds could not be loaded', async () => {
    stubOdds(async () =>
      Response.json(
        { detail: 'could not load the schedule from ESPN: ESPN returned HTTP 503 for week 7' },
        { status: 502 },
      ),
    )

    render(<PlayoffOdds onUse={() => {}} />)

    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('ESPN returned HTTP 503'),
    )
    expect(screen.getByRole('button', { name: 'Use odds' })).toBeDisabled()
  })
})
