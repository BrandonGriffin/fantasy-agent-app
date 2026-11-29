import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PlayoffDrafts from './PlayoffDrafts'
import type { PlayoffCombos } from './types'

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

type Route = (url: URL, init?: RequestInit) => Promise<Response>

function stubApi(route: Route) {
  const fetch = vi.fn((input: string, init?: RequestInit) =>
    route(new URL(input, 'http://localhost'), init),
  )
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function combosApi(body: PlayoffCombos = COMBOS): Route {
  return async (url, init) => {
    if (url.pathname === '/best-ball/playoff/refresh' && init?.method === 'POST') {
      return Response.json({
        fetched_at: body.fetched_at,
        rosters: 0,
        players: 0,
        skipped: [],
      })
    }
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
    const excluded = screen.getByRole('group', { name: 'Teams expected to miss the playoffs' })
    fireEvent.click(within(excluded).getByRole('button', { name: 'NYJ' }))

    await waitFor(() =>
      expect(comboUrls(fetch).at(-1)?.searchParams.getAll('exclude')).toEqual(['NYJ']),
    )
    expect(within(excluded).getByRole('button', { name: 'NYJ' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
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
    const byes = screen.getByRole('group', {
      name: 'Teams expected to get the round-1 bye',
    })
    fireEvent.click(within(byes).getByRole('button', { name: 'KC' }))

    expect(within(byes).getByRole('button', { name: 'KC' })).toHaveAttribute('aria-pressed', 'true')
    const excluded = screen.getByRole('group', {
      name: 'Teams expected to miss the playoffs',
    })
    expect(within(excluded).getByRole('button', { name: 'KC' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )

    unmount()
    render(<PlayoffDrafts />)

    const again = await screen.findByRole('group', {
      name: 'Teams expected to get the round-1 bye',
    })
    expect(within(again).getByRole('button', { name: 'KC' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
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

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Playoff sheet is not configured: set GOOGLE_SERVICE_ACCOUNT_FILE',
    )
  })

  it('reports an API that cannot be reached', async () => {
    stubApi(async () => {
      throw new TypeError('Failed to fetch')
    })

    render(<PlayoffDrafts />)

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not reach the API')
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
})
