import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DraftHelper from './DraftHelper'
import type { SuggestionsResponse } from './types'

const RESPONSE: SuggestionsResponse = {
  fetched_at: '2026-12-01T18:00:00Z',
  unknown: [],
  ownership_fetched_at: null,
  suggestions: [
    {
      name: 'DeVonta Smith',
      position: 'WR',
      nfl_team: 'PHI',
      adp: 40.5,
      value: 0.4,
      can_wait: false,
      ownership: 3.25,
      exposure: 0.25,
      score: 1.5,
      impacts: [
        { main: 'KC', secondary: 'PHI', rosters: 0, need_before: 1, need_after: 0, ideal: false, value: 1.5 },
      ],
    },
    {
      name: 'Jalen Hurts',
      position: 'QB',
      nfl_team: 'PHI',
      adp: null,
      value: 0,
      can_wait: true,
      ownership: null,
      exposure: 0,
      score: 0.92,
      impacts: [
        { main: 'KC', secondary: 'PHI', rosters: 2, need_before: 0, need_after: 0, ideal: true, value: 0.5 },
        { main: 'PHI', secondary: 'KC', rosters: 0, need_before: 2, need_after: 1, ideal: false, value: 0.17 },
      ],
    },
  ],
}

function stubSuggestions(respond: () => Promise<Response>) {
  const fetch = vi.fn((_input: string, _init?: RequestInit) => respond())
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function fillDraft(picks: string, taken = '') {
  fireEvent.change(screen.getByLabelText('My picks (one per line)'), { target: { value: picks } })
  fireEvent.change(screen.getByLabelText('Taken by others (optional)'), {
    target: { value: taken },
  })
}

describe('DraftHelper', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('sends the draft and shows ranked suggestions with reasons', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={['NYJ']} />)
    fireEvent.change(screen.getByLabelText('Site'), { target: { value: 'Underdog' } })
    fillDraft('Patrick Mahomes\n\nTravis Kelce\n', 'A.J. Brown')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, first, second] = within(table).getAllByRole('row')
    expect(first).toHaveTextContent('DeVonta Smith')
    expect(first).toHaveTextContent('40.5')
    expect(first).toHaveTextContent('3.3%')
    expect(first).toHaveTextContent('25%')
    expect(screen.getByText('Load a DraftKings draft to see DK own %.')).toBeInTheDocument()
    expect(first).toHaveTextContent('Completes KC → PHI (gap)')
    expect(second).toHaveTextContent('Jalen Hurts')
    expect(second).toHaveTextContent('Both QBs for KC → PHI')
    expect(second).toHaveTextContent('PHI → KC: 2 → 1 away')

    const [url, init] = fetch.mock.calls[0]
    expect(url).toBe('/best-ball/playoff/suggestions')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      platform: 'Underdog',
      picks: ['Patrick Mahomes', 'Travis Kelce'],
      taken: ['A.J. Brown'],
      exclude: ['NYJ'],
      value_weight: 1,
    })
  })

  it('sends the later pick and tags players who can wait for it', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.change(screen.getByLabelText('My pick after this one (optional)'), {
      target: { value: '30' },
    })
    fireEvent.change(screen.getByLabelText('Stack ↔ Value (1)'), { target: { value: '2.5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, first, second] = within(table).getAllByRole('row')
    expect(first).not.toHaveTextContent('likely there')
    expect(second).toHaveTextContent('likely there at pick 30')
    const body = JSON.parse(String(fetch.mock.calls[0][1]?.body))
    expect(body.later_pick).toBe(30)
    expect(body.value_weight).toBe(2.5)
  })

  it('lists names that are not on the ADP tab', async () => {
    stubSuggestions(async () => Response.json({ ...RESPONSE, unknown: ['Not A Player'] }))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Not A Player')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(await screen.findByText('Not on the ADP tab: Not A Player')).toBeInTheDocument()
  })

  it('shows the API error detail', async () => {
    stubSuggestions(async () =>
      Response.json({ detail: 'could not read the playoff sheet: timeout' }, { status: 502 }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'could not read the playoff sheet: timeout',
    )
  })

  it('remembers the draft in progress', () => {
    stubSuggestions(() => new Promise(() => {}))

    const { unmount } = render(<DraftHelper excluded={[]} />)
    fireEvent.change(screen.getByLabelText('Site'), { target: { value: 'Underdog' } })
    fillDraft('Patrick Mahomes', 'A.J. Brown')
    unmount()
    render(<DraftHelper excluded={[]} />)

    expect(screen.getByLabelText('Site')).toHaveValue('Underdog')
    expect(screen.getByLabelText('My picks (one per line)')).toHaveValue('Patrick Mahomes')
    expect(screen.getByLabelText('Taken by others (optional)')).toHaveValue('A.J. Brown')
  })
})
