import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { card, dashboard, weeks } from './fixtures'
import LeaderboardsPage from './LeaderboardsPage'
import type { LeaderboardDashboard, TopWeeksResponse } from './types'

const TOP_WEEKS: TopWeeksResponse = {
  scores: [
    {
      username: 'user01',
      points: 230.5,
      week: 8,
      weekly_rank: 1,
      league_id: 101,
      contest_name: 'NFL Best Ball $20M Millionaire [$3M to 1st] (Tournament)',
      league_size: 12,
      mine: false,
    },
    {
      username: 'fixture-me',
      points: 220.1,
      week: 4,
      weekly_rank: 1,
      league_id: 102,
      contest_name: 'NFL Best Ball $25K Play-Action (Tournament)',
      league_size: 12,
      mine: true,
    },
  ],
}

const LEAGUES = [
  card({
    league_id: 101,
    rank: 1,
    margin: 80,
    cutoff_rank: 3,
    cutoff_points: 1420,
    status: 'safe',
    advance_odds: 0.92,
    watched_opponents: ['user05'],
    prize_won: 20,
  }),
  card({
    league_id: 102,
    contest_name: 'NFL Best Ball $25K Play-Action (Tournament)',
    rank: 3,
    margin: -4,
    status: 'within_reach',
    advance_odds: 0.4,
    odds_history: [
      { week: 10, odds: 0.1 },
      { week: 11, odds: 0.4 },
    ],
    weeks: weeks([100, 180], [120, 110], [100, 100], [7, 1]),
  }),
  card({ league_id: 103, rank: 9, margin: -150, status: 'out', advance_odds: 0.01 }),
]

function stubApi(body: LeaderboardDashboard = dashboard(LEAGUES)) {
  const fetch = vi.fn(async (input: string) => {
    if (input.startsWith('/best-ball/leaderboards/top-weeks')) return Response.json(TOP_WEEKS)
    if (input === '/best-ball/leaderboards/dashboard') return Response.json(body)
    return new Response(null, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function cardNames() {
  return within(screen.getByRole('region', { name: /^Leagues/ }))
    .getAllByRole('article')
    .map((article) => article.getAttribute('aria-labelledby'))
}

describe('LeaderboardsPage', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('summarizes the season and shows a card per league', async () => {
    stubApi()

    render(<LeaderboardsPage />)

    expect(await screen.findByRole('heading', { name: /Leaderboards week 3/ })).toBeInTheDocument()
    const tiles = screen.getByText('Advancing now').closest('div') as HTMLElement
    expect(tiles).toHaveTextContent('Advancing now1 of 3')
    expect(screen.getByText('Expected to advance').closest('div')).toHaveTextContent('1.3')
    expect(screen.getByText('Currently winning').closest('div')).toHaveTextContent(
      'Currently winning$20in 1 of 3',
    )
    expect(cardNames()).toEqual(['league-101', 'league-102', 'league-103'])
    const [first] = screen.getAllByRole('article', { name: '$20M Millionaire [$3M to 1st]' })
    expect(first).toHaveTextContent('Safe')
    expect(first).toHaveTextContent('With user05')
    expect(first).toHaveTextContent('92%')
    expect(first).toHaveTextContent('Winning$20if it ended now')
    expect(within(first).getByRole('link')).toHaveAttribute(
      'href',
      'https://www.draftkings.com/contest/gamecenter/101',
    )
  })

  it('keeps the tournament list open and copies the advancing counts in order', async () => {
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    stubApi()

    const { unmount } = render(<LeaderboardsPage />)
    const summary = await screen.findByText('Advancing by tournament')
    fireEvent.click(summary)
    await waitFor(() => expect(summary.closest('details')).toHaveAttribute('open'))
    fireEvent.click(screen.getByRole('button', { name: 'Copy advancing' }))

    await waitFor(() => expect(writeText).toHaveBeenCalledWith('0\n1'))
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument()
    unmount()
    render(<LeaderboardsPage />)
    expect((await screen.findByText('Advancing by tournament')).closest('details')).toHaveAttribute(
      'open',
    )
  })

  it('re-sorts the cards and remembers the sort', async () => {
    stubApi()

    const { unmount } = render(<LeaderboardsPage />)
    await screen.findByRole('heading', { name: /Leaderboards/ })
    fireEvent.click(screen.getByRole('button', { name: 'Tight' }))

    expect(cardNames()).toEqual(['league-102', 'league-101', 'league-103'])
    unmount()
    render(<LeaderboardsPage />)
    await screen.findByRole('heading', { name: /Leaderboards/ })
    expect(screen.getByRole('button', { name: 'Tight' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('filters to one tournament', async () => {
    stubApi()

    render(<LeaderboardsPage />)
    await screen.findByRole('heading', { name: /Leaderboards/ })
    fireEvent.change(screen.getByLabelText('Tournament'), {
      target: { value: 'NFL Best Ball $25K Play-Action (Tournament)' },
    })

    expect(cardNames()).toEqual(['league-102'])
    expect(screen.getByText('Advancing now').closest('div')).toHaveTextContent('0 of 1')
  })

  it('recomputes form for the lookback you pick', async () => {
    stubApi()

    render(<LeaderboardsPage />)
    await screen.findByRole('heading', { name: /Leaderboards/ })
    const league = screen.getByRole('article', { name: '$25K Play-Action' })
    expect(league).toHaveTextContent('Last 2 wk+50.0')
    fireEvent.click(screen.getByRole('button', { name: '2 wk' }))
    expect(league).toHaveTextContent('Last 2 wk+50.0')
    expect(league).toHaveTextContent('▲ 30 wk 11')
  })

  it('lists leagues outside the cut that are gaining', async () => {
    stubApi()

    render(<LeaderboardsPage />)

    const watch = await screen.findByRole('region', { name: 'Ones to watch' })
    expect(within(watch).getAllByRole('listitem')).toHaveLength(1)
    expect(watch).toHaveTextContent('$25K Play-Action')
  })

  it('shows the best single weeks and can switch to mine', async () => {
    const fetch = stubApi()

    render(<LeaderboardsPage />)
    const table = await screen.findByRole('table', { name: 'Top single weeks' })
    await waitFor(() => expect(table).toHaveTextContent('user01230.50'))
    expect(table).toHaveTextContent('You220.10')
    fireEvent.click(screen.getByRole('button', { name: 'Mine' }))

    await waitFor(() =>
      expect(fetch.mock.calls.map(([input]) => input)).toContain(
        '/best-ball/leaderboards/top-weeks?limit=10&mine=true',
      ),
    )
  })

  it('shows 24 cards at a time', async () => {
    stubApi(dashboard(Array.from({ length: 30 }, (_, index) => card({ league_id: index + 1 }))))

    render(<LeaderboardsPage />)
    await screen.findByRole('heading', { name: /Leaderboards/ })

    expect(cardNames()).toHaveLength(24)
    fireEvent.click(screen.getByRole('button', { name: 'Show 6 more of 6' }))
    expect(cardNames()).toHaveLength(30)
  })

  it('shows every card with All, remembers it, and goes back to the top 24', async () => {
    stubApi(dashboard(Array.from({ length: 30 }, (_, index) => card({ league_id: index + 1 }))))

    const { unmount } = render(<LeaderboardsPage />)
    await screen.findByRole('heading', { name: /Leaderboards/ })
    const show = screen.getByRole('group', { name: 'Show' })
    fireEvent.click(within(show).getByRole('button', { name: 'All' }))

    expect(cardNames()).toHaveLength(30)
    expect(screen.queryByRole('button', { name: /more of/ })).not.toBeInTheDocument()
    unmount()

    render(<LeaderboardsPage />)
    await screen.findByRole('heading', { name: /Leaderboards/ })
    expect(cardNames()).toHaveLength(30)
    fireEvent.click(
      within(screen.getByRole('group', { name: 'Show' })).getByRole('button', { name: 'Top 24' }),
    )
    expect(cardNames()).toHaveLength(24)
  })

  it('shows why the leaderboards could not load', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          { detail: 'No best-ball league data: set BEST_BALL_DB to the league database' },
          { status: 503 },
        ),
      ),
    )

    render(<LeaderboardsPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent('set BEST_BALL_DB')
  })
})
