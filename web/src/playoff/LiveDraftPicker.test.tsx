import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DraftHelper from './DraftHelper'
import { DEFAULT_LIMITS } from './limits'
import { REFRESH_COOLDOWN_MS } from './LiveDraftPicker'
import type { DraftsResponse, LiveDraftResponse, SuggestionsResponse } from './types'

const DRAFTS: DraftsResponse = {
  drafts: [
    {
      contest_key: '100000102',
      entry_key: '200000102',
      tournament_name: 'PO $3 [20]',
      entry_fee: 3,
      draft_group_id: 900003,
      in_sheet: false,
      state: 'Live',
    },
    {
      contest_key: '100000101',
      entry_key: '200000101',
      tournament_name: null,
      entry_fee: null,
      draft_group_id: 900003,
      in_sheet: true,
      state: null,
    },
    {
      contest_key: '100000103',
      entry_key: '200000103',
      tournament_name: 'PO $5 [6]',
      entry_fee: 5,
      draft_group_id: 900003,
      in_sheet: true,
      state: 'Completed',
    },
  ],
}

const LIVE: LiveDraftResponse = {
  contest_key: '100000102',
  entry_key: '200000102',
  draft: {
    state: 'InProgress',
    next_pick_deadline: '2026-12-01T20:04:30Z',
    picks: [
      {
        overall: 1,
        round: 1,
        name: 'Patrick Mahomes',
        nfl_team: 'KC',
        drafter: 'fixture-me',
        mine: true,
      },
      {
        overall: 2,
        round: 1,
        name: 'A.J. Brown',
        nfl_team: 'PHI',
        drafter: 'user01',
        mine: false,
      },
      {
        overall: 3,
        round: 1,
        name: 'Josh Allen',
        nfl_team: 'BUF',
        drafter: 'user02',
        mine: false,
      },
      {
        overall: 4,
        round: 2,
        name: 'Travis Kelce',
        nfl_team: 'KC',
        drafter: 'fixture-me',
        mine: true,
      },
    ],
    my_upcoming_picks: [9, 12],
  },
  sheet: { sheet_row: 22, written: 3, error: null },
}

const SUGGESTIONS: SuggestionsResponse = {
  fetched_at: '2026-12-01T18:00:00Z',
  unknown: [],
  suggestions: [],
  ownership_fetched_at: '2026-12-01T20:01:00Z',
  field_drafts: 0,
  wild_card: { filled: 0, slots: 6, bye_players: 0, bye_cap: 3 },
  roster: { teams: [], rows: [], needs: [] },
  super_bowl_odds_fetched_at: null,
  simulation_runs: null,
  stats_through_week: null,
  availability_picks: 0,
}

function stubApi() {
  const fetch = vi.fn(async (input: string, _init?: RequestInit) => {
    if (input === '/best-ball/drafts?live=true') return Response.json(DRAFTS)
    if (input.startsWith('/best-ball/drafts/')) return Response.json(LIVE)
    if (input === '/best-ball/playoff/suggestions') return Response.json(SUGGESTIONS)
    return Response.json({ detail: 'not stubbed' }, { status: 404 })
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function calledUrls(fetch: ReturnType<typeof stubApi>): string[] {
  return fetch.mock.calls.map(([url]) => url)
}

async function loadDrafts() {
  fireEvent.click(screen.getByRole('button', { name: 'Load my drafts' }))
  return screen.findByRole('group', { name: 'New drafts' })
}

describe('LiveDraftPicker', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('lists new drafts first and tucks drafts already in the sheet away', async () => {
    stubApi()
    render(<DraftHelper excluded={[]} />)

    const fresh = await loadDrafts()

    expect(
      within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }),
    ).toBeInTheDocument()
    expect(screen.getByText('Already in sheet (1)')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '100000101', hidden: true })).toBeInTheDocument()
  })

  it('tucks finished drafts away from the rest', async () => {
    stubApi()
    render(<DraftHelper excluded={[]} />)

    await loadDrafts()

    expect(screen.getByText('Already in sheet (1)')).toBeInTheDocument()
    expect(screen.getByText('Finished (1)')).toBeInTheDocument()
    const finished = screen.getByRole('group', { name: 'Finished drafts', hidden: true })
    expect(
      within(finished).getByRole('button', { name: 'PO $5 [6] · 100000103', hidden: true }),
    ).toBeInTheDocument()
    const inSheet = screen.getByRole('group', { name: 'Drafts already in the sheet', hidden: true })
    expect(within(inSheet).queryByText(/100000103/)).not.toBeInTheDocument()
  })

  it('loads a draft, fills the picks read-only and suggests', async () => {
    const fetch = stubApi()
    render(<DraftHelper excluded={['NYJ']} />)

    const fresh = await loadDrafts()
    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))

    expect(await screen.findByText(/4 picks · loaded at/)).toBeInTheDocument()
    const picks = screen.getByLabelText('My picks (one per line)')
    expect(picks).toHaveValue('Patrick Mahomes\nTravis Kelce')
    expect(picks).toHaveAttribute('readonly')
    expect(screen.getByLabelText('Taken by others (optional)')).toHaveValue(
      'A.J. Brown\nJosh Allen',
    )
    expect(screen.getByLabelText('Site')).toBeDisabled()

    await screen.findByRole('table', { name: 'Suggested picks' })
    expect(calledUrls(fetch)).toEqual([
      '/best-ball/drafts?live=true',
      '/best-ball/drafts/100000102?entry=200000102&live=true&name=PO+%243+%5B20%5D&fee=3',
      '/best-ball/playoff/suggestions',
    ])
    const suggestionsCall = fetch.mock.calls[2]
    expect(JSON.parse(String(suggestionsCall[1]?.body))).toEqual({
      platform: 'DraftKings',
      picks: ['Patrick Mahomes', 'Travis Kelce'],
      taken: ['A.J. Brown', 'Josh Allen'],
      exclude: ['NYJ'],
      byes: [],
      value_weight: 1,
      odds_weight: 1,
      adjustments: {},
      later_pick: 12,
      position_limits: DEFAULT_LIMITS.DraftKings,
      simulation_weight: 1,
      pod_weight: 1,
      ceiling_weight: 1,
      returning: [],
      complete_bonus: 1,
      ideal_bonus: 0.5,
      wild_card_bonus: 0.25,
      can_wait_factor: 0.5,
      bye_over_cap_factor: 0.8,
      teammate_factor: 0.75,
      new_team_factor: 0.5,
      overlap_factor: 0.5,
      clash_factor: 0.25,
      second_bye_factor: 0.25,
      trend_weight: 0.25,
      contest_key: '100000102',
      upcoming_picks: [12],
    })
  })

  it('blocks refreshing again until the cooldown passes', async () => {
    const fetch = stubApi()
    render(<DraftHelper excluded={[]} />)
    const fresh = await loadDrafts()

    vi.useFakeTimers({ shouldAdvanceTime: true })
    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))
    await screen.findByText(/4 picks · loaded at/)

    const refresh = screen.getByRole('button', { name: 'Refresh picks' })
    expect(refresh).toBeDisabled()
    fireEvent.click(refresh)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(REFRESH_COOLDOWN_MS)
    })
    expect(refresh).toBeEnabled()
    const draftCalls = calledUrls(fetch).filter((url) => url.startsWith('/best-ball/drafts/'))
    expect(draftCalls).toHaveLength(1)
  })

  it('remembers the chosen draft so it can be refreshed after a reload', async () => {
    const fetch = stubApi()
    const { unmount } = render(<DraftHelper excluded={[]} />)
    const fresh = await loadDrafts()
    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))
    await screen.findByText(/4 picks · loaded at/)
    unmount()
    fetch.mockClear()

    render(<DraftHelper excluded={[]} />)
    fireEvent.click(screen.getByRole('button', { name: 'Refresh picks' }))

    await screen.findByText(/4 picks · loaded at/)
    expect(calledUrls(fetch)[0]).toBe(
      '/best-ball/drafts/100000102?entry=200000102&live=true&name=PO+%243+%5B20%5D&fee=3',
    )
  })

  it('says what it filled into the sheet', async () => {
    stubApi()
    render(<DraftHelper excluded={[]} />)
    const fresh = await loadDrafts()

    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))

    expect(await screen.findByText('Sheet: filled 3 cells at row 22')).toBeInTheDocument()
  })

  it('asks whether a draft is fast or slow and saves the answer', async () => {
    const fetch = stubApi()
    fetch.mockImplementation(async (input: string, init?: RequestInit) => {
      if (input === '/best-ball/drafts?live=true') return Response.json(DRAFTS)
      if (input === '/best-ball/drafts/100000102/speed' && init?.method === 'PUT') {
        return Response.json({ sheet_row: 22, written: 1, error: null, draft_speed: 'Slow' })
      }
      if (input.startsWith('/best-ball/drafts/')) return Response.json(LIVE)
      return Response.json(SUGGESTIONS)
    })
    render(<DraftHelper excluded={[]} />)
    const fresh = await loadDrafts()
    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))

    const speed = await screen.findByRole('group', { name: 'Draft speed' })
    fireEvent.click(within(speed).getByRole('button', { name: 'Slow' }))

    expect(await screen.findByText('Sheet: filled 3 cells at row 22 · Slow')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Draft speed' })).not.toBeInTheDocument()
    const put = fetch.mock.calls.find(([url]) => url === '/best-ball/drafts/100000102/speed')
    expect(put?.[1]?.body).toBe(JSON.stringify({ speed: 'Slow' }))
  })

  it('does not ask about speed when the sheet already has it', async () => {
    const fetch = stubApi()
    fetch.mockImplementation(async (input: string) => {
      if (input === '/best-ball/drafts?live=true') return Response.json(DRAFTS)
      if (input.startsWith('/best-ball/drafts/')) {
        return Response.json({ ...LIVE, sheet: { ...LIVE.sheet, draft_speed: 'Fast' } })
      }
      return Response.json(SUGGESTIONS)
    })
    render(<DraftHelper excluded={[]} />)
    const fresh = await loadDrafts()
    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))

    expect(await screen.findByText('Sheet: filled 3 cells at row 22 · Fast')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Draft speed' })).not.toBeInTheDocument()
  })

  it('shows why the sheet could not be filled', async () => {
    const fetch = stubApi()
    fetch.mockImplementation(async (input: string) => {
      if (input === '/best-ball/drafts?live=true') return Response.json(DRAFTS)
      if (input.startsWith('/best-ball/drafts/')) {
        return Response.json({
          ...LIVE,
          sheet: {
            sheet_row: null,
            written: 0,
            error: 'share the sheet as an Editor',
          },
        })
      }
      return Response.json(SUGGESTIONS)
    })
    render(<DraftHelper excluded={[]} />)
    const fresh = await loadDrafts()

    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Sheet not updated: share the sheet as an Editor',
    )
  })

  it('lets you go back to typing picks by hand', async () => {
    stubApi()
    render(<DraftHelper excluded={[]} />)
    const fresh = await loadDrafts()
    fireEvent.click(within(fresh).getByRole('button', { name: 'PO $3 [20] · 100000102' }))
    await screen.findByText(/4 picks · loaded at/)

    fireEvent.click(screen.getByRole('button', { name: 'Edit by hand' }))

    expect(screen.getByLabelText('My picks (one per line)')).not.toHaveAttribute('readonly')
    expect(screen.getByLabelText('Site')).toBeEnabled()
  })

  it('shows API errors for the drafts list', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        Response.json(
          {
            detail: 'DraftKings username is not configured: set DRAFTKINGS_USERNAME',
          },
          { status: 503 },
        ),
      ),
    )
    render(<DraftHelper excluded={[]} />)

    fireEvent.click(screen.getByRole('button', { name: 'Load my drafts' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'DraftKings username is not configured',
    )
  })
})
