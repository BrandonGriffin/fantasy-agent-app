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

    await screen.findByText(/94 games left/)
    const afc = screen.getByRole('table', { name: 'AFC playoff odds' })
    const [header, buf, pit, , nyj] = within(afc).getAllByRole('row')
    expect(header).toHaveTextContent('TeamPlayoffsByeSuper BowlAdjStatus')
    expect(buf).toHaveTextContent('BUF100%82%40%')
    expect(pit).toHaveTextContent('PIT87%<1%')
    expect(nyj).toHaveTextContent('NYJ<1%')
    expect(screen.getByRole('table', { name: 'NFC playoff odds' })).toHaveTextContent('SF')
  })

  it('pre-fills teams under 15% as missing the playoffs and teams over 50% as byes', async () => {
    stubOdds(async () => Response.json(ODDS))
    const onUse = vi.fn()

    render(<PlayoffOdds onUse={onUse} />)
    await screen.findByText(/94 games left/)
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

  it('asks for odds with your adjustments and shows them in the team row', async () => {
    const fetch = stubOdds(async () =>
      Response.json({
        ...ODDS,
        adjustments: { BUF: -3 },
        teams: ODDS.teams.map((row) => (row.team === 'BUF' ? { ...row, adjustment: -3 } : row)),
      }),
    )

    render(<PlayoffOdds onUse={() => {}} adjustments={{ BUF: -3 }} />)

    await screen.findByText(/94 games left/)
    const afc = screen.getByRole('table', { name: 'AFC playoff odds' })
    const buf = within(afc)
      .getAllByRole('row')
      .find((row) => within(row).queryByRole('rowheader', { name: 'BUF' }))
    expect(buf).toHaveTextContent('BUF100%82%40%-3')
    expect(fetch.mock.calls[0][0]).toBe('/best-ball/playoff/odds?adjust=BUF%3A-3')
  })

  it('adds, replaces and removes adjustments', async () => {
    stubOdds(async () => Response.json(ODDS))
    const onAdjust = vi.fn()

    render(<PlayoffOdds onUse={() => {}} adjustments={{ KC: 2 }} onAdjust={onAdjust} />)
    fireEvent.change(screen.getByLabelText('Team'), { target: { value: 'BUF' } })
    fireEvent.change(screen.getByLabelText('Points'), { target: { value: '-3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adjust' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove KC adjustment' }))

    expect(onAdjust).toHaveBeenNthCalledWith(1, { KC: 2, BUF: -3 })
    expect(onAdjust).toHaveBeenNthCalledWith(2, {})
  })

  it('holds Use odds until the odds match your adjustments', async () => {
    stubOdds(async () => Response.json(ODDS))

    render(<PlayoffOdds onUse={() => {}} adjustments={{ BUF: -3 }} />)

    expect(await screen.findByText('Re-simulating with your adjustments…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Use odds' })).toBeDisabled()
  })

  it('uses your cutoffs for missing the playoffs and byes, and remembers them', async () => {
    stubOdds(async () => Response.json(ODDS))
    const onUse = vi.fn()

    render(<PlayoffOdds onUse={onUse} />)
    await screen.findByText(/94 games left/)
    fireEvent.change(screen.getByLabelText('Out if playoff odds under %'), {
      target: { value: '5' },
    })
    fireEvent.change(screen.getByLabelText('Bye if bye odds over %'), { target: { value: '85' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use odds' }))

    expect(onUse).toHaveBeenCalledWith({ excluded: ['ARI', 'NYJ'], byes: ['SF'] })
    expect(screen.getByText(/teams under 5% to make the playoffs/)).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem('playoff-odds-cutoffs') ?? '{}')).toEqual({
      missBelow: 5,
      byeAbove: 85,
    })
  })

  it('starts from the cutoffs you saved', async () => {
    localStorage.setItem('playoff-odds-cutoffs', JSON.stringify({ missBelow: 5, byeAbove: 85 }))
    stubOdds(async () => Response.json(ODDS))
    const onUse = vi.fn()

    render(<PlayoffOdds onUse={onUse} />)
    await screen.findByText(/94 games left/)
    fireEvent.click(screen.getByRole('button', { name: 'Use odds' }))

    expect(screen.getByLabelText('Out if playoff odds under %')).toHaveValue(5)
    expect(onUse).toHaveBeenCalledWith({ excluded: ['ARI', 'NYJ'], byes: ['SF'] })
  })

  it('keeps the last valid cutoff while you type one out of range', async () => {
    stubOdds(async () => Response.json(ODDS))
    const onUse = vi.fn()

    render(<PlayoffOdds onUse={onUse} />)
    await screen.findByText(/94 games left/)
    fireEvent.change(screen.getByLabelText('Bye if bye odds over %'), { target: { value: '150' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use odds' }))

    expect(onUse).toHaveBeenCalledWith({
      excluded: ['ARI', 'ATL', 'LV', 'NYJ'],
      byes: ['BUF', 'SF'],
    })
  })

  it('lists every team before the odds load so you can still set them', () => {
    stubOdds(() => new Promise(() => {}))

    render(<PlayoffOdds onUse={() => {}} excluded={['NYJ']} byes={['BUF']} />)

    const afc = screen.getByRole('table', { name: 'AFC playoff odds' })
    expect(within(afc).getAllByRole('rowheader')).toHaveLength(16)
    expect(within(afc).getByText('14 in, 1 bye, 1 out')).toBeInTheDocument()
    const nyj = screen.getByRole('group', { name: 'NYJ status' })
    expect(within(nyj).getByRole('button', { name: 'Out' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('sets a team in, on a bye or out', async () => {
    stubOdds(async () => Response.json(ODDS))
    const onStatus = vi.fn()

    render(<PlayoffOdds onUse={() => {}} onStatus={onStatus} />)
    await screen.findByText(/94 games left/)
    const pit = screen.getByRole('group', { name: 'PIT status' })
    fireEvent.click(within(pit).getByRole('button', { name: 'Bye' }))
    fireEvent.click(within(pit).getByRole('button', { name: 'Out' }))

    expect(onStatus).toHaveBeenNthCalledWith(1, 'PIT', 'bye')
    expect(onStatus).toHaveBeenNthCalledWith(2, 'PIT', 'out')
  })

  it('hands the loaded odds to the page', async () => {
    stubOdds(async () => Response.json(ODDS))
    const onOdds = vi.fn()

    render(<PlayoffOdds onUse={() => {}} onOdds={onOdds} />)

    await waitFor(() => expect(onOdds).toHaveBeenCalledWith(ODDS))
  })
})
