import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { card, dashboard } from './fixtures'
import LeaderboardsPage, { SYNC_POLL_MS } from './LeaderboardsPage'
import type { SyncStatus } from './types'

const IDLE: SyncStatus = {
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

const RUNNING: SyncStatus = {
  ...IDLE,
  state: 'running',
  started_at: '2026-12-01T13:00:00Z',
  message: 'syncing 473 leagues for the 2026 season',
}

const DONE: SyncStatus = {
  ...RUNNING,
  state: 'done',
  finished_at: '2026-12-01T13:04:00Z',
  message: '473 new weeks stored across 473 leagues',
  weeks_added: 473,
}

function stubApi(server: { status: SyncStatus }, post: () => Promise<Response>) {
  const fetch = vi.fn(async (input: string, init?: RequestInit) => {
    if (input === '/best-ball/leaderboards/dashboard') return Response.json(dashboard([card()]))
    if (input.startsWith('/best-ball/leaderboards/top-weeks')) return Response.json({ scores: [] })
    if (input === '/best-ball/leaderboards/underdog')
      return Response.json({ captured_at: null, tournaments: [], teams: [] })
    if (input === '/best-ball/leaderboards/drafters')
      return Response.json({ captured_at: null, updated_at: null, tournaments: [], teams: [] })
    if (input === '/best-ball/leaderboards/sync' && init?.method === 'POST') return post()
    if (input === '/best-ball/leaderboards/sync') return Response.json(server.status)
    return new Response(null, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function dashboardLoads(fetch: ReturnType<typeof stubApi>) {
  return fetch.mock.calls.filter(([input]) => input === '/best-ball/leaderboards/dashboard').length
}

describe('Sync from DraftKings', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.useFakeTimers({ shouldAdvanceTime: true })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('asks first, shows progress, then reloads the leaderboards when done', async () => {
    vi.stubGlobal(
      'confirm',
      vi.fn(() => true),
    )
    const server = { status: IDLE }
    const fetch = stubApi(server, async () => {
      server.status = RUNNING
      return Response.json(RUNNING, { status: 202 })
    })

    render(<LeaderboardsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Sync from DraftKings' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Syncing: syncing 473 leagues for the 2026 season',
    )
    expect(screen.getByRole('button', { name: 'Syncing…' })).toBeDisabled()
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('calls DraftKings'))

    server.status = DONE
    await act(() => vi.advanceTimersByTimeAsync(SYNC_POLL_MS))

    expect(await screen.findByText(/473 new weeks stored across 473 leagues/)).toBeInTheDocument()
    await waitFor(() => expect(dashboardLoads(fetch)).toBe(2))
  })

  it('does nothing if you cancel', async () => {
    vi.stubGlobal(
      'confirm',
      vi.fn(() => false),
    )
    const post = vi.fn(async () => Response.json(RUNNING))
    stubApi({ status: IDLE }, post)

    render(<LeaderboardsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Sync from DraftKings' }))

    expect(post).not.toHaveBeenCalled()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('shows why a sync failed', async () => {
    stubApi(
      {
        status: {
          ...DONE,
          state: 'failed',
          message: 'DraftKings rejected the session cookie (HTTP 401)',
        },
      },
      async () => Response.json(RUNNING),
    )

    render(<LeaderboardsPage />)

    expect(await screen.findByRole('alert')).toHaveTextContent('rejected the session cookie')
  })

  it('says which settings are missing when the sync cannot start', async () => {
    vi.stubGlobal(
      'confirm',
      vi.fn(() => true),
    )
    stubApi({ status: IDLE }, async () =>
      Response.json({ detail: "Can't sync yet: set DRAFTKINGS_USER_KEY" }, { status: 503 }),
    )

    render(<LeaderboardsPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Sync from DraftKings' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('DRAFTKINGS_USER_KEY')
  })

  it('picks up a sync that is already running', async () => {
    stubApi({ status: RUNNING }, async () => Response.json(RUNNING))

    render(<LeaderboardsPage />)

    expect(await screen.findByRole('status')).toHaveTextContent('Syncing:')
  })
})
