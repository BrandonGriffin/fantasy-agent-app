import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { card, dashboard } from './fixtures'
import LeaderboardsPage from './LeaderboardsPage'

const IDLE = {
  state: 'idle',
  started_at: null,
  finished_at: null,
  message: null,
  leagues: 0,
  weeks_added: 0,
  odds_weeks_added: 0,
  requests: 0,
  failures: [],
}

function stubApi(post: () => Promise<Response>) {
  const fetch = vi.fn(async (input: string, init?: RequestInit) => {
    if (input === '/best-ball/leaderboards/dashboard') return Response.json(dashboard([card()]))
    if (input.startsWith('/best-ball/leaderboards/top-weeks')) return Response.json({ scores: [] })
    if (input === '/best-ball/leaderboards/underdog')
      return Response.json({ captured_at: null, tournaments: [], teams: [] })
    if (input === '/best-ball/leaderboards/drafters')
      return Response.json({ captured_at: null, updated_at: null, tournaments: [], teams: [] })
    if (input === '/best-ball/leaderboards/sync') return Response.json(IDLE)
    if (input === '/best-ball/leaderboards/advancement' && init?.method === 'POST') return post()
    return new Response(null, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
}

function confirms(answer: boolean) {
  vi.stubGlobal(
    'confirm',
    vi.fn(() => answer),
  )
}

describe('Mark who advanced', () => {
  afterEach(() => {
    localStorage.clear()
  })

  it('asks first, then says how many teams advanced and what it wrote', async () => {
    confirms(true)
    stubApi(async () =>
      Response.json({ teams: 471, advanced: 98, written: 942, not_final: 0, not_stored: 2 }),
    )

    render(<LeaderboardsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Mark who advanced' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      '98 of 471 DraftKings teams advanced; 942 cells updated (2 not in the stored leagues).',
    )
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('season sheet'))
  })

  it('does nothing if you cancel', async () => {
    confirms(false)
    const post = vi.fn(async () => Response.json({}))
    stubApi(post)

    render(<LeaderboardsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Mark who advanced' }))

    expect(post).not.toHaveBeenCalled()
  })

  it('says why it could not mark yet', async () => {
    confirms(true)
    stubApi(async () =>
      Response.json(
        {
          detail:
            "No league's regular season is final yet: sync once the last week's games are done",
        },
        { status: 409 },
      ),
    )

    render(<LeaderboardsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Mark who advanced' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('regular season is final yet')
  })
})
