import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PlayoffDrafts from './PlayoffDrafts'
import type { PlayoffCombos, PlayoffOdds } from './types'

const COMBOS: PlayoffCombos = {
  fetched_at: '2026-12-01T18:00:00Z',
  excluded: [],
  combos: [
    { main: 'KC', secondary: 'PHI', rosters: 2, ideal: 1 },
    { main: 'PHI', secondary: 'KC', rosters: 1, ideal: 0 },
  ],
  gaps: [
    { main: 'KC', secondary: 'DET' },
    { main: 'DET', secondary: 'KC' },
  ],
  rosters: [],
  skipped: [],
}

const ODDS: PlayoffOdds = {
  fetched_at: '2026-12-01T18:00:00Z',
  season: 2026,
  runs: 10000,
  games_left: 94,
  adjustments: {},
  teams: [
    ['BUF', 'AFC', 1, 0.82],
    ['NYJ', 'AFC', 0.01, 0],
    ['SF', 'NFC', 1, 0.87],
    ['CAR', 'NFC', 0.47, 0],
  ].map(([team, conference, playoffs, bye]) => ({
    team: team as string,
    conference: conference as 'AFC' | 'NFC',
    rating: 0,
    adjustment: 0,
    playoffs: playoffs as number,
    division: 0,
    bye: bye as number,
    super_bowl: 0,
    champion: 0,
  })),
  super_bowls: [],
}

type Route = (url: URL, init?: RequestInit) => Promise<Response>

function stubApi(route: Route) {
  const fetch = vi.fn((input: string, init?: RequestInit) =>
    route(new URL(input, 'http://localhost'), init),
  )
  vi.stubGlobal('fetch', fetch)
  return fetch
}

const MATCHUP_ODDS: PlayoffOdds = {
  ...ODDS,
  teams: [
    ...ODDS.teams,
    { ...ODDS.teams[0], team: 'KC', super_bowl: 0.2 },
    { ...ODDS.teams[2], team: 'PHI', super_bowl: 0.1 },
  ].map((row) => (row.team === 'BUF' ? { ...row, super_bowl: 0.4 } : row)),
  super_bowls: [
    { afc: 'BUF', nfc: 'SF', odds: 0.18 },
    { afc: 'KC', nfc: 'SF', odds: 0.06 },
    { afc: 'KC', nfc: 'PHI', odds: 0.03 },
    { afc: 'BUF', nfc: 'PHI', odds: 0.02 },
  ],
}

function openSetup() {
  fireEvent.click(screen.getByRole('tab', { name: 'Season setup' }))
}

function openDraft() {
  fireEvent.click(screen.getByRole('tab', { name: 'Draft' }))
}

function statusButton(team: string, status: 'In' | 'Bye' | 'Out') {
  return within(screen.getByRole('group', { name: `${team} status` })).getByRole('button', {
    name: status,
  })
}

function combosApi(body: PlayoffCombos = COMBOS, odds: PlayoffOdds = ODDS): Route {
  return async (url, init) => {
    if (url.pathname === '/best-ball/playoff/refresh' && init?.method === 'POST') {
      return Response.json({
        fetched_at: body.fetched_at,
        rosters: 0,
        players: 0,
        skipped: [],
      })
    }
    if (url.pathname === '/best-ball/playoff/odds') return Response.json(odds)
    if (url.pathname === '/best-ball/playoff/combos') {
      return Response.json({
        ...body,
        excluded: url.searchParams.getAll('exclude'),
      })
    }
    return new Response(null, { status: 404 })
  }
}

function comboUrls(fetch: ReturnType<typeof stubApi>) {
  return fetch.mock.calls
    .map(([input]) => new URL(input, 'http://localhost'))
    .filter((url) => url.pathname === '/best-ball/playoff/combos')
}

describe('PlayoffDrafts', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('shows an AFC-QB grid and an NFC-QB grid of all teams', async () => {
    stubApi(combosApi())

    render(<PlayoffDrafts />)

    const afc = await screen.findByRole('table', {
      name: 'AFC QB, NFC partner',
    })
    const nfc = screen.getByRole('table', { name: 'NFC QB, AFC partner' })
    expect(within(afc).getAllByRole('rowheader')).toHaveLength(16)
    expect(within(afc).getAllByRole('columnheader')).toHaveLength(17)
    expect(within(nfc).getByRole('rowheader', { name: 'PHI' })).toBeInTheDocument()
  })

  it('shows roster counts and marks combos with both quarterbacks', async () => {
    stubApi(combosApi())

    render(<PlayoffDrafts />)

    const covered = await screen.findByLabelText('KC QB with PHI: 2 rosters, 1 with both QBs')
    expect(covered).toHaveTextContent('2')
    expect(covered).toHaveTextContent('★1')
    expect(screen.getByLabelText('PHI QB with KC: 1 roster')).not.toHaveTextContent('★')
  })

  it('lists the thinnest combos with their coverage', async () => {
    stubApi(
      combosApi({
        ...COMBOS,
        health: [
          {
            main: 'KC',
            secondary: 'DET',
            rosters: 0,
            best: null,
            coverage: 0,
            super_bowl_odds: 0.05,
            thin: 2,
          },
          {
            main: 'KC',
            secondary: 'PHI',
            rosters: 2,
            best: 0.3,
            coverage: 0.51,
            super_bowl_odds: 0.08,
            thin: 1.5,
          },
        ],
      }),
    )

    render(<PlayoffDrafts />)

    const table = await screen.findByRole('table', { name: 'Thinnest combos' })
    const [, first, second] = within(table).getAllByRole('row')
    expect(first).toHaveTextContent('KC QB + DET')
    expect(first).toHaveTextContent('–')
    expect(second).toHaveTextContent('KC QB + PHI')
    expect(second).toHaveTextContent('30%')
    expect(second).toHaveTextContent('51%')
  })

  it('marks combos no roster has as gaps', async () => {
    stubApi(combosApi())

    render(<PlayoffDrafts />)

    const gap = await screen.findByLabelText('KC QB with DET: gap')
    expect(gap).toHaveClass('combo-gap')
    expect(screen.getByLabelText('KC QB with PHI: 2 rosters, 1 with both QBs')).not.toHaveClass(
      'combo-gap',
    )
    expect(screen.getByText(/2 of 512 combos covered/)).toBeInTheDocument()
  })

  it('excludes a team, refetches without it, and remembers the choice', async () => {
    const fetch = stubApi(combosApi())

    const { unmount } = render(<PlayoffDrafts />)
    await screen.findByRole('table', { name: 'AFC QB, NFC partner' })
    openSetup()
    fireEvent.click(statusButton('NYJ', 'Out'))

    await waitFor(() =>
      expect(comboUrls(fetch).at(-1)?.searchParams.getAll('exclude')).toEqual(['NYJ']),
    )
    expect(statusButton('NYJ', 'Out')).toHaveAttribute('aria-pressed', 'true')
    openDraft()
    const afc = screen.getByRole('table', { name: 'AFC QB, NFC partner' })
    expect(within(afc).queryByRole('rowheader', { name: 'NYJ' })).not.toBeInTheDocument()
    expect(within(afc).getAllByRole('rowheader')).toHaveLength(15)

    unmount()
    render(<PlayoffDrafts />)

    await waitFor(() =>
      expect(comboUrls(fetch).at(-1)?.searchParams.getAll('exclude')).toEqual(['NYJ']),
    )
  })

  it('marks expected bye teams separately and remembers them', async () => {
    stubApi(combosApi())

    const { unmount } = render(<PlayoffDrafts />)
    await screen.findByRole('table', { name: 'AFC QB, NFC partner' })
    openSetup()
    fireEvent.click(statusButton('KC', 'Bye'))

    expect(statusButton('KC', 'Bye')).toHaveAttribute('aria-pressed', 'true')
    expect(statusButton('KC', 'Out')).toHaveAttribute('aria-pressed', 'false')
    expect(JSON.parse(localStorage.getItem('playoff-bye-teams') ?? '[]')).toEqual(['KC'])

    unmount()
    render(<PlayoffDrafts />)

    expect(statusButton('KC', 'Bye')).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows the API error detail', async () => {
    stubApi(async () =>
      Response.json(
        {
          detail: 'Playoff sheet is not configured: set GOOGLE_SERVICE_ACCOUNT_FILE',
        },
        { status: 503 },
      ),
    )

    render(<PlayoffDrafts />)

    await waitFor(() =>
      expect(screen.getAllByRole('alert').map((alert) => alert.textContent)).toContain(
        'Playoff sheet is not configured: set GOOGLE_SERVICE_ACCOUNT_FILE',
      ),
    )
  })

  it('reports an API that cannot be reached', async () => {
    stubApi(async () => {
      throw new TypeError('Failed to fetch')
    })

    render(<PlayoffDrafts />)

    await waitFor(() =>
      expect(screen.getAllByRole('alert').map((alert) => alert.textContent)).toContain(
        'Could not reach the API',
      ),
    )
  })

  it('pre-fills the missing-playoffs and bye toggles from the odds', async () => {
    const fetch = stubApi(combosApi())

    render(<PlayoffDrafts />)
    await screen.findByRole('table', { name: 'AFC QB, NFC partner' })
    openSetup()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Use odds' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Use odds' }))

    expect(statusButton('NYJ', 'Out')).toHaveAttribute('aria-pressed', 'true')
    expect(statusButton('CAR', 'In')).toHaveAttribute('aria-pressed', 'true')
    expect(statusButton('SF', 'Bye')).toHaveAttribute('aria-pressed', 'true')
    expect(JSON.parse(localStorage.getItem('playoff-excluded-teams') ?? '[]')).toEqual(['NYJ'])
    expect(JSON.parse(localStorage.getItem('playoff-bye-teams') ?? '[]')).toEqual(['BUF', 'SF'])
    await waitFor(() =>
      expect(comboUrls(fetch).at(-1)?.searchParams.getAll('exclude')).toEqual(['NYJ']),
    )
  })

  it('re-reads the sheet and refetches when refreshed', async () => {
    const fetch = stubApi(combosApi())

    render(<PlayoffDrafts />)
    await screen.findByRole('table', { name: 'AFC QB, NFC partner' })
    fireEvent.click(screen.getByRole('button', { name: 'Re-read sheet' }))

    await waitFor(() => expect(comboUrls(fetch)).toHaveLength(2))
    expect(fetch).toHaveBeenCalledWith('/best-ball/playoff/refresh', {
      method: 'POST',
    })
  })

  it('lists sheet blocks that could not be read', async () => {
    stubApi(
      combosApi({
        ...COMBOS,
        skipped: [{ block: 3, sheet_row: 44, reason: 'Entry Fee: not a dollar amount' }],
      }),
    )

    render(<PlayoffDrafts />)

    expect(
      await screen.findByText('Sheet row 44: Entry Fee: not a dollar amount'),
    ).toBeInTheDocument()
  })

  it('remembers rating adjustments and asks for odds with them', async () => {
    const fetch = stubApi(combosApi())

    const { unmount } = render(<PlayoffDrafts />)
    await screen.findByRole('table', { name: 'AFC QB, NFC partner' })
    openSetup()
    fireEvent.change(screen.getByLabelText('Team'), { target: { value: 'KC' } })
    fireEvent.change(screen.getByLabelText('Points'), { target: { value: '-3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Adjust' }))

    expect(JSON.parse(localStorage.getItem('playoff-odds-adjustments') ?? '{}')).toEqual({ KC: -3 })
    unmount()
    render(<PlayoffDrafts />)

    await waitFor(() =>
      expect(
        fetch.mock.calls
          .map(([input]) => new URL(input, 'http://localhost'))
          .filter((url) => url.pathname === '/best-ball/playoff/odds')
          .at(-1)
          ?.searchParams.getAll('adjust'),
      ).toEqual(['KC:-3']),
    )
  })

  it('opens on the Draft tab and remembers the tab you picked', async () => {
    stubApi(combosApi())

    const { unmount } = render(<PlayoffDrafts />)
    expect(screen.getByRole('tab', { name: 'Draft' })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByRole('table', { name: 'AFC QB, NFC partner' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Use odds' })).not.toBeInTheDocument()
    openSetup()
    expect(screen.getByRole('button', { name: 'Use odds' })).toBeVisible()

    unmount()
    render(<PlayoffDrafts />)

    expect(screen.getByRole('tab', { name: 'Season setup' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  })

  it('orders the grid by Super Bowl odds and shades gaps by matchup odds', async () => {
    stubApi(combosApi(COMBOS, MATCHUP_ODDS))

    render(<PlayoffDrafts />)

    const afc = await screen.findByRole('table', { name: 'AFC QB, NFC partner' })
    await waitFor(() =>
      expect(
        within(afc)
          .getAllByRole('rowheader')
          .slice(0, 3)
          .map((cell) => cell.textContent),
      ).toEqual(['BUF', 'KC', 'BAL']),
    )
    const likeliest = screen.getByLabelText('BUF QB with SF: gap, 18% Super Bowl')
    const weaker = screen.getByLabelText('KC QB with SF: gap, 6% Super Bowl')
    expect(likeliest.style.getPropertyValue('--gap-strength')).toBe('1')
    expect(Number(weaker.style.getPropertyValue('--gap-strength'))).toBeCloseTo(1 / 3)
  })

  it('lists the likeliest Super Bowls you have no roster for', async () => {
    stubApi(combosApi(COMBOS, MATCHUP_ODDS))

    render(<PlayoffDrafts />)

    const gaps = await screen.findByRole('complementary', { name: 'Biggest gaps' })
    expect(
      within(gaps)
        .getAllByRole('listitem')
        .map((item) => item.textContent),
    ).toEqual(['BUF vs SF 18%', 'KC vs SF 6%', 'BUF vs PHI 2%'])
  })
})
