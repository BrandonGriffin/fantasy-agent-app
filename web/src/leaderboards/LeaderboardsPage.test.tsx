import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { card, dashboard, weeks } from './fixtures'
import LeaderboardsPage from './LeaderboardsPage'
import { TOURNAMENT_ORDER } from './tournamentOrder'
import type {
  DraftersBoard,
  LeaderboardDashboard,
  RoundBoard,
  TopWeeksResponse,
  UnderdogBoard,
} from './types'

const NO_UNDERDOG: UnderdogBoard = { captured_at: null, tournaments: [], teams: [] }
const NO_DRAFTERS: DraftersBoard = {
  captured_at: null,
  updated_at: null,
  tournaments: [],
  teams: [],
}

const DRAFTERS: DraftersBoard = {
  captured_at: '2026-12-15T12:00:00Z',
  updated_at: '2026-12-15T11:00:00Z',
  tournaments: [
    {
      name: '$3 Drafters Early Mini',
      entries: 2,
      advancing: 1,
      payouts: 12,
      entrants: 9336,
      best_place: 165,
    },
  ],
  teams: [
    {
      league_id: 2,
      tournament: '$3 Drafters Early Mini',
      place: 2000,
      entrants: 9336,
      points: 1800.5,
      payout: 0,
    },
    {
      league_id: 1,
      tournament: '$3 Drafters Early Mini',
      place: 165,
      entrants: 9336,
      points: 2033.38,
      payout: 12,
    },
  ],
}

const UNDERDOG: UnderdogBoard = {
  captured_at: '2026-12-15T12:00:00Z',
  tournaments: [
    {
      name: 'The Puppy',
      round_title: 'Qualifiers',
      status: 'live',
      advancing_spots: 2,
      entries: 3,
      captured: 2,
      advancing_source: 'payouts' as const,
      advancing: 1,
      payouts: 5,
      payout_per_team: 5,
    },
  ],
  teams: [
    {
      draft_id: 'draft-2',
      link: 'https://app.underdogfantasy.com/draft/draft-2',
      tournament: 'The Puppy',
      title: 'Sheet 3',
      draft_type: 'fast',
      drafted_at: '2026-05-17T18:24:59Z',
      place: 9,
      points: 1339.12,
      advancing: false,
      payout: 0,
      margin: -431.22,
    },
    {
      draft_id: 'draft-1',
      link: 'https://app.underdogfantasy.com/draft/draft-1',
      tournament: 'The Puppy',
      title: 'The Puppy',
      draft_type: 'fast',
      drafted_at: '2026-05-17T18:24:59Z',
      place: 1,
      points: 1800.5,
      advancing: true,
      payout: 5,
      margin: null,
    },
  ],
}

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

function stubApi(
  body: LeaderboardDashboard = dashboard(LEAGUES),
  underdog = NO_UNDERDOG,
  drafters = NO_DRAFTERS,
  round: RoundBoard | null = null,
) {
  const fetch = vi.fn(async (input: string, init?: RequestInit) => {
    if (input === '/best-ball/leaderboards/round/2')
      return round
        ? Response.json(round)
        : Response.json({ detail: 'No draft groups for round 2' }, { status: 404 })
    if (input.startsWith('/best-ball/leaderboards/top-weeks')) return Response.json(TOP_WEEKS)
    if (input === '/best-ball/leaderboards/underdog' && init?.method === 'POST')
      return Response.json({ tournaments: 1, teams: 2, pods: 1, unrecognized: 0 })
    if (input === '/best-ball/leaderboards/underdog') return Response.json(underdog)
    if (input === '/best-ball/leaderboards/drafters' && init?.method === 'POST')
      return Response.json({ teams: 2, unrecognized: 1 })
    if (input === '/best-ball/leaderboards/drafters') return Response.json(drafters)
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

const ROUND: RoundBoard = {
  round: 2,
  fetched_at: '2026-12-18T02:00:00Z',
  pods: [
    {
      contest_id: 202,
      contest_name: 'NFL Best Ball $50K Play-Action Round 2 (Round 2)',
      entry_name: null,
      link: 'https://www.draftkings.com/contest/gamecenter/202',
      entrants: 6,
      rank: 1,
      points: 80,
      leader_points: 80,
      margin: 10,
      leading: true,
      minutes_remaining: 600,
      max_minutes_remaining: 1200,
      fetched_at: '2026-12-18T02:00:00Z',
      teams: [],
    },
  ],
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

  it('keeps the tournament list open and copies one line per sheet row', async () => {
    const writeText = vi.fn(async () => {})
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    stubApi(dashboard(LEAGUES), UNDERDOG)

    const { unmount } = render(<LeaderboardsPage />)
    const summary = await screen.findByText('Advancing by tournament')
    fireEvent.click(summary)
    await waitFor(() => expect(summary.closest('details')).toHaveAttribute('open'))
    fireEvent.click(screen.getByRole('button', { name: 'Copy advancing' }))

    await waitFor(() => expect(writeText).toHaveBeenCalled())
    const lines = (writeText.mock.calls[0] as unknown as [string])[0].split('\n')
    const row = (label: string) => lines[TOURNAMENT_ORDER.indexOf(label)]
    expect(lines).toHaveLength(TOURNAMENT_ORDER.length)
    expect(row('$25K Play-Action')).toBe('0')
    expect(row('$20M Millionaire')).toBe('1')
    expect(row('Puppy')).toBe('1')
    expect(row('Frenchie Eliminator')).toBe('0')
    expect(row('UDFA')).toBe('')
    expect(screen.getByText(/No data yet, copied as blank lines: .*UDFA,/)).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument()
    unmount()
    render(<LeaderboardsPage />)
    expect((await screen.findByText('Advancing by tournament')).closest('details')).toHaveAttribute(
      'open',
    )
  })

  it('lists Underdog teams by tournament with links out and imports a paste', async () => {
    const fetch = stubApi(dashboard(LEAGUES), UNDERDOG)

    render(<LeaderboardsPage />)

    const table = await screen.findByRole('table', { name: 'Underdog by tournament' })
    expect(within(table).getByRole('row', { name: /Puppy/ })).toHaveTextContent(
      'Puppy1 (top 2)2 of 3$5',
    )
    expect(screen.queryByText(/counted as not advancing/)).not.toBeInTheDocument()
    expect(screen.getByText('Currently winning').closest('div')).toHaveTextContent(
      'Currently winning$25DraftKings $20 in 1 of 3, Underdog $5',
    )
    const byTournament = screen.getByRole('table', { name: 'Advancing by tournament' })
    const rows = within(byTournament)
      .getAllByRole('row')
      .map((row) => row.textContent)
    expect(rows.slice(1)).toEqual(['$25K Play-Action01', '$20M Millionaire12', 'Puppy13'])
    const teams = screen.getByRole('table', { name: 'Underdog teams' })
    const [, first, ninth] = within(teams).getAllByRole('row')
    expect(first).toHaveTextContent('1st Adv.')
    expect(ninth).toHaveTextContent('9th1339.12−431.2')
    expect(within(ninth).getByRole('link', { name: 'Sheet 3' })).toHaveAttribute(
      'href',
      'https://app.underdogfantasy.com/draft/draft-2',
    )

    fireEvent.change(screen.getByLabelText('Underdog responses'), {
      target: { value: '{"drafts": []}' },
    })
    const underdogForm = screen.getByLabelText('Underdog responses').closest('form') as HTMLElement
    fireEvent.click(within(underdogForm).getByRole('button', { name: 'Import' }))

    expect(await screen.findByText('Imported 1 tournaments, 2 teams, 1 pods.')).toBeInTheDocument()
    const posted = fetch.mock.calls.find(([, init]) => init?.method === 'POST')
    expect(JSON.parse(posted?.[1]?.body as string)).toEqual({ text: '{"drafts": []}' })
    await waitFor(() =>
      expect(
        fetch.mock.calls.filter(
          ([url, init]) => url === '/best-ball/leaderboards/underdog' && !init,
        ),
      ).toHaveLength(2),
    )
  })

  it('counts paid Drafters teams as advancing and adds their payouts', async () => {
    const fetch = stubApi(dashboard(LEAGUES), UNDERDOG, DRAFTERS)

    render(<LeaderboardsPage />)

    const table = await screen.findByRole('table', { name: 'Drafters by tournament' })
    expect(within(table).getByRole('row', { name: /Early Mini/ })).toHaveTextContent(
      '$3 Drafters Early Mini12165th of 9,336$12',
    )
    expect(screen.getByText('Currently winning').closest('div')).toHaveTextContent(
      'Currently winning$37DraftKings $20 in 1 of 3, Underdog $5, Drafters $12',
    )
    expect(screen.getByText('Advancing now').closest('div')).toHaveTextContent(
      'Advancing now3 of 8DraftKings 1 of 3, Underdog 1 of 3, Drafters 1 of 2',
    )
    expect(
      screen.getByRole('option', { name: 'All tournaments (3/8 advancing)' }),
    ).toBeInTheDocument()
    const byTournament = screen.getByRole('table', { name: 'Advancing by tournament' })
    const last = within(byTournament).getAllByRole('row').at(-1)
    expect(last).toHaveTextContent('$3 Drafters Early Mini12')
    const [, best] = within(screen.getByRole('table', { name: 'Drafters teams' })).getAllByRole(
      'row',
    )
    expect(best).toHaveTextContent('165th of 9,3362033.38$12')

    fireEvent.change(screen.getByLabelText('Drafters responses'), {
      target: { value: '{"contests": []}' },
    })
    const form = screen.getByLabelText('Drafters responses').closest('form') as HTMLElement
    fireEvent.click(within(form).getByRole('button', { name: 'Import' }))

    expect(
      await screen.findByText('Imported 2 teams; 1 other responses skipped.'),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(
        fetch.mock.calls.filter(
          ([url, init]) => url === '/best-ball/leaderboards/drafters' && !init,
        ),
      ).toHaveLength(2),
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

  it('shows the live round and folds the regular season away while a round is on', async () => {
    stubApi(dashboard(LEAGUES), NO_UNDERDOG, NO_DRAFTERS, ROUND)

    render(<LeaderboardsPage />)

    const round = await screen.findByRole('region', { name: 'Round 2' })
    expect(round).toHaveTextContent('Leading 1 of 1 pod')
    expect(await screen.findByRole('article', { name: '$50K Play-Action Round 2' })).toBeVisible()
    const season = screen.getByText('Regular season').closest('details') as HTMLDetailsElement
    expect(season.open).toBe(false)
    expect(screen.getByText('Advancing now')).not.toBeVisible()
  })

  it('keeps the regular season open when there is no live round', async () => {
    stubApi()

    render(<LeaderboardsPage />)

    expect(await screen.findByText('Advancing now')).toBeVisible()
    expect(screen.queryByRole('region', { name: 'Round 2' })).toBeNull()
  })

  it('remembers opening the regular season during a round', async () => {
    stubApi(dashboard(LEAGUES), NO_UNDERDOG, NO_DRAFTERS, ROUND)
    const { unmount } = render(<LeaderboardsPage />)
    await screen.findByRole('article', { name: '$50K Play-Action Round 2' })
    const season = screen.getByText('Regular season').closest('details') as HTMLDetailsElement

    season.open = true
    fireEvent(season, new Event('toggle'))
    unmount()
    render(<LeaderboardsPage />)
    await screen.findByRole('article', { name: '$50K Play-Action Round 2' })

    expect(screen.getByText('Advancing now')).toBeVisible()
  })
})
