import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DraftHelper from './DraftHelper'
import { DEFAULT_LIMITS } from './limits'
import type { SuggestionsResponse } from './types'

const RESPONSE: SuggestionsResponse = {
  fetched_at: '2026-12-01T18:00:00Z',
  unknown: [],
  ownership_fetched_at: null,
  field_drafts: 4,
  wild_card: { filled: 4, slots: 6, bye_players: 2, bye_cap: 3 },
  roster: {
    teams: ['KC', 'PHI'],
    rows: [
      { slot: 'QB', players: [{ name: 'Patrick Mahomes', position: 'QB', nfl_team: 'KC' }] },
      { slot: 'RB', players: [{ name: 'Saquon Barkley', position: 'RB', nfl_team: 'PHI' }] },
      { slot: 'WR', players: [] },
      { slot: 'WR', players: [] },
      { slot: 'TE', players: [{ name: 'Travis Kelce', position: 'TE', nfl_team: 'KC' }] },
      { slot: 'FLX', players: [] },
    ],
    needs: ['WR', 'WR', 'FLX'],
  },
  super_bowl_odds_fetched_at: '2026-12-01T18:05:00Z',
  simulation_runs: null,
  stats_through_week: null,
  availability_picks: 358,
  suggestions: [
    {
      name: 'DeVonta Smith',
      position: 'WR',
      nfl_team: 'PHI',
      adp: 40.5,
      value: 0.4,
      can_wait: false,
      availability: 0.12,
      ownership: 3.25,
      exposure: 0.25,
      field_ownership: 0.75,
      on_bye: false,
      wild_card_gain: 1,
      capped: null,
      simulation: null,
      score: 1.5,
      impacts: [
        {
          main: 'KC',
          secondary: 'PHI',
          rosters: 0,
          need_before: 1,
          need_after: 0,
          ideal: false,
          value: 1.5,
          super_bowl_odds: 0.18,
        },
      ],
    },
    {
      name: 'Jalen Hurts',
      position: 'QB',
      nfl_team: 'PHI',
      adp: null,
      value: 0,
      can_wait: true,
      availability: 1,
      ownership: null,
      exposure: 0,
      field_ownership: 0,
      on_bye: true,
      wild_card_gain: 0,
      capped: null,
      simulation: null,
      score: 0.92,
      impacts: [
        {
          main: 'KC',
          secondary: 'PHI',
          rosters: 2,
          need_before: 0,
          need_after: 0,
          ideal: true,
          value: 0.5,
          super_bowl_odds: 0.18,
        },
        {
          main: 'PHI',
          secondary: 'KC',
          rosters: 0,
          need_before: 2,
          need_after: 1,
          ideal: false,
          value: 0.17,
          super_bowl_odds: 0.003,
        },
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
  fireEvent.change(screen.getByLabelText('My picks (one per line)'), {
    target: { value: picks },
  })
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
    fireEvent.change(screen.getByLabelText('Site'), {
      target: { value: 'Underdog' },
    })
    fillDraft('Patrick Mahomes\n\nTravis Kelce\n', 'A.J. Brown')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, first, why, second] = within(table).getAllByRole('row')
    expect(first).toHaveTextContent('DeVonta Smith')
    expect(first).toHaveTextContent('40.5')
    expect(first).toHaveTextContent('3.3%')
    expect(first).toHaveTextContent('25%')
    expect(screen.getByText('Load a DraftKings draft to see DK own %.')).toBeInTheDocument()
    expect(why).toHaveTextContent('Completes KC → PHI (gap)')
    expect(second).toHaveTextContent('Jalen Hurts')
    fireEvent.click(within(table).getByRole('button', { name: 'Jalen Hurts' }))
    expect(within(table).getByText(/Both QBs for KC → PHI/)).toHaveTextContent(
      'PHI → KC: 2 → 1 away',
    )
    expect(within(table).queryByText(/Completes KC → PHI/)).not.toBeInTheDocument()

    const [url, init] = fetch.mock.calls[0]
    expect(url).toBe('/best-ball/playoff/suggestions')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      platform: 'Underdog',
      picks: ['Patrick Mahomes', 'Travis Kelce'],
      taken: ['A.J. Brown'],
      exclude: ['NYJ'],
      byes: [],
      value_weight: 1,
      odds_weight: 1,
      adjustments: {},
      position_limits: DEFAULT_LIMITS.Underdog,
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
    })
  })

  it('greys out capped players but keeps them, and sends the limits for the site', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    const fetch = stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        suggestions: [{ ...hurts, capped: 'Already 2 QB (max 2)' }, smith],
      }),
    )
    const limits = {
      ...DEFAULT_LIMITS,
      DraftKings: { ...DEFAULT_LIMITS.DraftKings, QB: { min: 1, max: 2 } },
    }

    render(<DraftHelper excluded={[]} limits={limits} />)
    fillDraft('Patrick Mahomes\nJosh Allen')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, capped, top, why] = within(table).getAllByRole('row')
    expect(capped).toHaveClass('suggestion-capped')
    expect(capped).toHaveTextContent('Already 2 QB (max 2)')
    expect(top).toHaveClass('suggestion-top')
    expect(why).toHaveTextContent('Completes KC → PHI')
    expect(screen.getByText(/Greyed players are over a position limit/)).toBeInTheDocument()
    const body = JSON.parse(String(fetch.mock.calls[0][1]?.body))
    expect(body.position_limits.QB).toEqual({ min: 1, max: 2 })
  })

  it('sends the later pick and shows the odds each player is still there', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.change(screen.getByLabelText('My pick after this one (optional)'), {
      target: { value: '30' },
    })
    fireEvent.change(screen.getByLabelText(/Stack or value/), {
      target: { value: '2.5' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, first, , second] = within(table).getAllByRole('row')
    expect(first).toHaveTextContent('12% there at pick 30')
    expect(second).toHaveTextContent('100% there at pick 30')
    expect(screen.getByText(/how far 358 picks in your finished drafts landed/)).toBeInTheDocument()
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
    fireEvent.change(screen.getByLabelText('Site'), {
      target: { value: 'Underdog' },
    })
    fillDraft('Patrick Mahomes', 'A.J. Brown')
    unmount()
    render(<DraftHelper excluded={[]} />)

    expect(screen.getByLabelText('Site')).toHaveValue('Underdog')
    expect(screen.getByLabelText('My picks (one per line)')).toHaveValue('Patrick Mahomes')
    expect(screen.getByLabelText('Taken by others (optional)')).toHaveValue('A.J. Brown')
  })

  it('sends bye teams and shows the Wild Card lineup, bye tags and starters gained', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} byes={['PHI']} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body)).byes).toEqual(['PHI'])
    expect(
      screen.getByText('Wild Card lineup: 4/6 filled · 2 players on bye teams'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    const [, , why, second] = within(table).getAllByRole('row')
    expect(why).toHaveTextContent('+1 Wild Card starter')
    expect(second).toHaveTextContent('bye')
  })

  it('warns when the roster has more bye-team players than the cap', async () => {
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        wild_card: { filled: 3, slots: 6, bye_players: 4, bye_cap: 3 },
      }),
    )

    render(<DraftHelper excluded={[]} byes={['PHI']} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '4 players on bye teams (cap 3): make sure you can fill a Wild Card lineup',
    )
  })

  it('leaves the Wild Card lineup out when no bye teams are set', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    expect(screen.queryByText(/Wild Card lineup/)).not.toBeInTheDocument()
    expect(table).not.toHaveTextContent('Wild Card starter')
  })

  it('lays out my team by lineup slot and NFL team, with the slots still open', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes\nSaquon Barkley')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'My team' })
    const [header, qb, rb] = within(table).getAllByRole('row')
    const cells = (row: HTMLElement) =>
      Array.from(row.querySelectorAll('th, td'), (cell) => cell.textContent)
    expect(cells(header)).toEqual(['Slot', 'KC', 'PHI'])
    expect(cells(qb)).toEqual(['QB', 'Patrick Mahomes', ''])
    expect(cells(rb)).toEqual(['RB', '', 'Saquon Barkley'])
    expect(screen.getByText('Needs: WR, WR, FLX')).toBeInTheDocument()
  })

  it('shows no team table before any pick is on the ADP tab', async () => {
    stubSuggestions(async () =>
      Response.json({ ...RESPONSE, roster: { teams: [], rows: [], needs: [] } }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Someone Unknown')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    await screen.findByRole('table', { name: 'Suggested picks' })
    expect(screen.queryByRole('table', { name: 'My team' })).not.toBeInTheDocument()
  })

  it('shows the Super Bowl odds of each combo and that combos were weighted by them', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, , why] = within(table).getAllByRole('row')
    expect(why).toHaveTextContent('Completes KC → PHI (gap) · 18% SB')
    fireEvent.click(within(table).getByRole('button', { name: 'Jalen Hurts' }))
    expect(within(table).getByText(/Both QBs for KC → PHI/)).toHaveTextContent(
      'PHI → KC: 2 → 1 away · <1% SB',
    )
    expect(screen.getByText(/Combos weighted by Super Bowl odds from ESPN at/)).toBeInTheDocument()
  })

  it('turns the odds weighting off with the slider at 0', async () => {
    const fetch = stubSuggestions(async () =>
      Response.json({ ...RESPONSE, super_bowl_odds_fetched_at: null }),
    )

    render(<DraftHelper excluded={[]} />)
    fireEvent.change(screen.getByLabelText(/Super Bowl matchup odds/), { target: { value: '0' } })
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    await screen.findByRole('table', { name: 'Suggested picks' })
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body)).odds_weight).toBe(0)
    expect(screen.queryByText(/Super Bowl odds/)).not.toBeInTheDocument()
  })

  it('shows how often each player would be in the lineup and the points he adds', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        simulation_runs: 2000,
        stats_through_week: 12,
        suggestions: [
          {
            ...smith,
            simulation: {
              points: 12.34,
              counted: 0.62,
              games: 2.4,
              per_game: 14.26,
              season_games: 11,
              injury_status: 'Questionable',
              best_matchup: { opponent: 'NYG', factor: 1.084, share: 0.5 },
              worst_matchup: { opponent: 'BUF', factor: 0.94, share: 0.45 },
              recent: { games: 4, mean: 17.24, share: 0.243, share_of: 'targets', usage: 1.08 },
              future: [
                { pick: 20, name: 'Emmett Johnson', position: 'RB' },
                { pick: 29, name: 'Deebo Samuel Sr.', position: 'WR' },
                { pick: 32, name: 'T.J. Hockenson', position: 'TE' },
                { pick: 41, name: 'Chuba Hubbard', position: 'RB' },
                { pick: 44, name: 'Kyler Murray', position: 'QB' },
              ],
            },
          },
          hurts,
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [header, first, why, second] = within(table).getAllByRole('row')
    expect(header).toHaveTextContent('Lineup')
    expect(first).toHaveTextContent('62%')
    expect(first).toHaveTextContent('12.3')
    expect(why).toHaveTextContent(
      'In your lineup 62% of playoff weeks · 2.4 games · +12.3 pts · 14.3 pts/game (11 games this season) · Questionable',
    )
    expect(why).toHaveTextContent('Likely matchups vs an average team: NYG +8%, BUF −6%')
    expect(why).toHaveTextContent('Last 4 games: 17.2 pts/game, 24% of targets (usage +8%)')
    expect(why).toHaveTextContent(
      'Simulated with your later picks: Emmett Johnson (RB, 20), Deebo Samuel Sr. (WR, 29), T.J. Hockenson (TE, 32), Chuba Hubbard (RB, 41), +1 more',
    )
    expect(within(second).getAllByText('–').length).toBeGreaterThanOrEqual(2)
    expect(
      screen.getByText(
        /2,000 simulated playoffs, with points per game from Sleeper stats through week 12/,
      ),
    ).toBeInTheDocument()
  })

  it('says when a player is discounted for the teammates already on the roster', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        suggestions: [{ ...smith, teammates: 4, stack_factor: 0.75 }, hurts],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, , why] = within(table).getAllByRole('row')
    expect(why).toHaveTextContent(`You already have 4 ${smith.nfl_team} players: score × 0.75`)
  })

  it('says when a player would add a team past the cap', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        suggestions: [{ ...smith, teams: 4, team_factor: 0.5 }, hurts],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, , why] = within(table).getAllByRole('row')
    expect(why).toHaveTextContent(
      `You already have 4 teams; ${smith.nfl_team} would be team 5: score × 0.50`,
    )
  })

  it('fills an Underdog draft from a pasted board and simulates its pod', async () => {
    const board = {
      teams: 6,
      picks: [
        {
          overall: 1,
          round: 1,
          seat: 1,
          name: 'Christian McCaffrey',
          position: 'RB',
          nfl_team: 'SF',
          matched: true,
          mine: false,
        },
        {
          overall: 2,
          round: 1,
          seat: 2,
          name: 'Jahmyr Gibbs',
          position: 'RB',
          nfl_team: 'DET',
          matched: true,
          mine: true,
        },
      ],
      next_pick: 11,
      my_upcoming_picks: [11, 14, 23],
      unmatched: [],
    }
    const fetch = vi.fn(async (input: string, _init?: RequestInit) =>
      input === '/best-ball/playoff/board'
        ? Response.json(board)
        : Response.json({ ...RESPONSE, simulation_runs: 2000, pod_opponents: 5, pod_win: 0.42 }),
    )
    vi.stubGlobal('fetch', fetch)

    render(<DraftHelper excluded={[]} />)
    fireEvent.change(screen.getByLabelText('Site'), { target: { value: 'Underdog' } })
    fireEvent.change(screen.getByLabelText('Underdog draft board'), {
      target: { value: 'pasted board' },
    })
    fireEvent.change(screen.getByLabelText('My seat'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('Teams advancing'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Read board' }))

    expect(
      await screen.findByText(
        'Your pod top-2 chance now: 42.0%, with your later picks as simulated (an even share is 33.3%)',
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/Picks filled from the Underdog board/)).toBeInTheDocument()
    expect(screen.getByLabelText('My picks (one per line)')).toHaveValue('Jahmyr Gibbs')
    const [, init] = fetch.mock.calls[1]
    expect(JSON.parse(String(init?.body))).toMatchObject({
      platform: 'Underdog',
      picks: ['Jahmyr Gibbs'],
      taken: ['Christian McCaffrey'],
      later_pick: 14,
      upcoming_picks: [14, 23],
      board: [
        { overall: 1, name: 'Christian McCaffrey', mine: false },
        { overall: 2, name: 'Jahmyr Gibbs', mine: true },
      ],
      pod_size: 6,
      advancing: 2,
    })
  })

  it('suggests nothing for a board with all your picks in', async () => {
    const board = {
      teams: 6,
      picks: [
        {
          overall: 2,
          round: 1,
          seat: 2,
          name: 'Jahmyr Gibbs',
          position: 'RB',
          nfl_team: 'DET',
          matched: true,
          mine: true,
        },
      ],
      next_pick: 61,
      my_upcoming_picks: [],
      unmatched: [],
      draft_id: null,
      saved: false,
      sheet: null,
    }
    const fetch = vi.fn(async (_input: string, _init?: RequestInit) => Response.json(board))
    vi.stubGlobal('fetch', fetch)

    render(<DraftHelper excluded={[]} />)
    fireEvent.change(screen.getByLabelText('Underdog draft board'), {
      target: { value: 'pasted board' },
    })
    fireEvent.change(screen.getByLabelText('My seat'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Read board' }))

    expect(
      await screen.findByText(
        'All your picks are in on this board, so there’s nothing to suggest.',
      ),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('My picks (one per line)')).toHaveValue('Jahmyr Gibbs')
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/best-ball/playoff/board'])
  })

  it('sorts the suggestions by a column and back, keeping the top pick marked', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    const simulation = {
      points: 12.34,
      counted: 0.62,
      games: 2.4,
      per_game: 14.26,
      season_games: 11,
      injury_status: null,
    }
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        simulation_runs: 2000,
        pod_opponents: 5,
        suggestions: [
          { ...smith, simulation: { ...simulation, pod_win: 0.31 } },
          { ...hurts, simulation: { ...simulation, pod_win: 0.4 } },
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))
    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const names = () =>
      within(table)
        .getAllByRole('rowheader')
        .map((cell) => within(cell).getAllByRole('button')[0].textContent)

    expect(names()).toEqual(['DeVonta Smith', 'Jalen Hurts'])
    fireEvent.click(within(table).getByRole('button', { name: /^Pod/ }))
    expect(names()).toEqual(['Jalen Hurts', 'DeVonta Smith'])
    expect(within(table).getByRole('columnheader', { name: /^Pod/ })).toHaveAttribute(
      'aria-sort',
      'descending',
    )
    fireEvent.click(within(table).getByRole('button', { name: /^Pod/ }))
    expect(names()).toEqual(['DeVonta Smith', 'Jalen Hurts'])
    expect(table.querySelector('.suggestion-top')).toHaveTextContent('DeVonta Smith')
  })

  it('shows your roster’s pod win chance now for a loaded draft', async () => {
    stubSuggestions(async () =>
      Response.json({ ...RESPONSE, simulation_runs: 2000, pod_opponents: 5, pod_win: 0.176 }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(
      await screen.findByText(
        'Your pod win chance now: 17.6%, with your later picks as simulated (an even share is 16.7%)',
      ),
    ).toBeInTheDocument()
  })

  it('sends the last pod chance with the next request for the same roster only', async () => {
    const fetch = stubSuggestions(async () =>
      Response.json({ ...RESPONSE, simulation_runs: 2000, pod_opponents: 5, pod_win: 0.1 }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))
    await screen.findByRole('table', { name: 'Suggested picks' })
    fillDraft('Patrick Mahomes\nTravis Kelce')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
    await screen.findByRole('table', { name: 'Suggested picks' })
    fillDraft('Jalen Hurts')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))

    const sent = fetch.mock.calls.map(([, init]) => JSON.parse(String(init?.body)))
    expect(sent[0]).not.toHaveProperty('pod_win')
    expect(sent[1]).toMatchObject({ pod_win: 0.1 })
    expect(sent[2]).not.toHaveProperty('pod_win')
  })

  it('shows each player’s chance to win the pod for a loaded draft', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    const simulation = {
      points: 12.34,
      counted: 0.62,
      games: 2.4,
      per_game: 14.26,
      season_games: 11,
      injury_status: null,
    }
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        simulation_runs: 2000,
        pod_opponents: 5,
        suggestions: [
          { ...smith, simulation: { ...simulation, pod_win: 0.31 } },
          { ...hurts, simulation: { ...simulation, pod_win: null } },
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [header, first, why, second] = within(table).getAllByRole('row')
    expect(header).toHaveTextContent('Pod')
    expect(first).toHaveTextContent('31%')
    expect(why).toHaveTextContent(
      'Wins your pod in 31% of Wild Card weeks against the other 5 rosters',
    )
    expect(second).toHaveTextContent('–')
    expect(screen.getByText(/outscores the other 5 rosters in your draft/)).toBeInTheDocument()
  })

  it('shows what a spiky player adds to your best playoffs', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    const simulation = {
      points: 6.2,
      counted: 0.5,
      games: 2.4,
      per_game: 11.5,
      season_games: 11,
      injury_status: null,
    }
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        simulation_runs: 2000,
        suggestions: [
          { ...smith, simulation: { ...simulation, tail_points: 14.25 } },
          { ...hurts, simulation: { ...simulation, tail_points: 5.9 } },
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, , why] = within(table).getAllByRole('row')
    expect(why).toHaveTextContent('+14.3 pts in your best 10% of playoffs (+6.2 on average)')
    expect(within(table).getAllByText(/best 10% of playoffs/)).toHaveLength(1)
  })

  it('shows how your other drafts cover each Super Bowl and discounts overlap', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        other_drafts: 4,
        super_bowl_exposure: [
          { afc: 'KC', nfc: 'PHI', odds: 0.18, rosters: 3 },
          { afc: 'BUF', nfc: 'DET', odds: 0.12, rosters: 0 },
        ],
        suggestions: [
          { ...smith, super_bowl_overlap: 0.6 },
          { ...hurts, super_bowl_overlap: null },
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, , why] = within(table).getAllByRole('row')
    expect(why).toHaveTextContent(
      `When ${smith.nfl_team} makes the Super Bowl, 60% of your other 4 drafts already have 3+ players in it: score × 0.70`,
    )
    expect(within(table).getAllByText(/makes the Super Bowl/)).toHaveLength(1)
    expect(
      screen.getByText(
        'Your other 4 drafts with 3+ players in the likeliest Super Bowls: KC–PHI 18%: 3 · BUF–DET 12%: 0',
      ),
    ).toBeInTheDocument()
  })

  it('leaves out the pod column without a loaded draft', async () => {
    stubSuggestions(async () => Response.json({ ...RESPONSE, simulation_runs: 2000 }))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    expect(within(table).getAllByRole('row')[0]).not.toHaveTextContent('Pod')
  })

  it('says when an injured player is counted out, and sends who is coming back', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    const fetch = stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        simulation_runs: 2000,
        suggestions: [
          {
            ...smith,
            simulation: {
              points: 0,
              counted: 0,
              games: 2.4,
              per_game: 0,
              season_games: 9,
              injury_status: 'IR',
              ruled_out: true,
            },
          },
          hurts,
        ],
      }),
    )

    const { unmount } = render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.change(screen.getByLabelText('Back for the playoffs (one per line)'), {
      target: { value: 'Puka Nacua\n\n' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    expect(table).toHaveTextContent('IR: counted as out for the playoffs')
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body)).returning).toEqual(['Puka Nacua'])
    unmount()

    render(<DraftHelper excluded={[]} />)
    expect(screen.getByLabelText('Back for the playoffs (one per line)')).toHaveValue(
      'Puka Nacua\n\n',
    )
  })

  it('says when points per game come from ADP alone', async () => {
    stubSuggestions(async () => Response.json({ ...RESPONSE, simulation_runs: 2000 }))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(
      await screen.findByText(/points per game from ADP alone \(Sleeper stats unavailable\)/),
    ).toBeInTheDocument()
  })

  it('sends the simulation weight from the slider and remembers it', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    const { unmount } = render(<DraftHelper excluded={[]} />)
    fireEvent.change(screen.getByLabelText(/Simulated playoff lineups/), {
      target: { value: '2.5' },
    })
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    await screen.findByRole('table', { name: 'Suggested picks' })
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body)).simulation_weight).toBe(2.5)
    unmount()

    render(<DraftHelper excluded={[]} />)
    expect(screen.getByLabelText(/Simulated playoff lineups/)).toHaveValue('2.5')
  })

  it('sends each bonus and discount, shows its value, and resets them', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fireEvent.change(screen.getByLabelText(/Completing a combo/), { target: { value: '2.5' } })
    fireEvent.change(screen.getByLabelText(/Likely there at your next pick/), {
      target: { value: '1' },
    })
    expect(screen.getByLabelText(/Completing a combo/)).toHaveAccessibleName(/\+2\.50/)
    expect(screen.getByText('× 1.00')).toBeInTheDocument()
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    await screen.findByRole('table', { name: 'Suggested picks' })
    const body = JSON.parse(String(fetch.mock.calls[0][1]?.body))
    expect(body.complete_bonus).toBe(2.5)
    expect(body.can_wait_factor).toBe(1)
    expect(body.ideal_bonus).toBe(0.5)

    fireEvent.change(screen.getByLabelText(/Stack or value/), { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Reset weights' }))
    expect(screen.getByLabelText(/Completing a combo/)).toHaveValue('1')
    expect(screen.getByLabelText(/Stack or value/)).toHaveValue('1')
  })

  it('keeps saved bonuses and replaces broken ones with the defaults', () => {
    localStorage.setItem(
      'playoff-draft-in-progress',
      JSON.stringify({ bonuses: { idealBonus: 2, canWaitFactor: 4 } }),
    )

    render(<DraftHelper excluded={[]} />)

    expect(screen.getByLabelText(/Second QB for a combo/)).toHaveValue('2')
    expect(screen.getByLabelText(/Likely there at your next pick/)).toHaveValue('0.5')
  })

  it('turns the lineup simulation off with the slider at 0', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fireEvent.change(screen.getByLabelText(/Simulated playoff lineups/), {
      target: { value: '0' },
    })
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body)).simulation_weight).toBe(0)
    expect(within(table).queryByText('Lineup')).not.toBeInTheDocument()
    expect(screen.queryByText(/simulated/)).not.toBeInTheDocument()
  })

  it('starts the slider at 0 if the old checkbox was turned off', () => {
    localStorage.setItem('playoff-draft-in-progress', JSON.stringify({ simulate: false }))

    render(<DraftHelper excluded={[]} />)

    expect(screen.getByLabelText(/Simulated playoff lineups/)).toHaveValue('0')
  })

  it('says when lineups could not be simulated', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(
      await screen.findByText('Playoff odds unavailable, so lineups were not simulated.'),
    ).toBeInTheDocument()
  })

  it('says when the Super Bowl odds could not be read', async () => {
    stubSuggestions(async () => Response.json({ ...RESPONSE, super_bowl_odds_fetched_at: null }))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(
      await screen.findByText('Super Bowl odds unavailable, so combos are not weighted.'),
    ).toBeInTheDocument()
  })

  it('sends your rating adjustments with the draft', async () => {
    const fetch = stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} adjustments={{ KC: -3 }} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    await screen.findByRole('table', { name: 'Suggested picks' })
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body)).adjustments).toEqual({ KC: -3 })
  })

  it('shows how often each player went in the finished drafts you loaded', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    expect(within(table).getByRole('columnheader', { name: 'Field' })).toBeInTheDocument()
    const [, first] = within(table).getAllByRole('row')
    expect(first).toHaveTextContent('3.3%75%')
    expect(
      screen.getByText(
        'Field % is how often each player went in the 4 finished drafts you loaded.',
      ),
    ).toBeInTheDocument()
  })

  it('explains the empty field column before any loaded draft has finished', async () => {
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        field_drafts: 0,
        suggestions: RESPONSE.suggestions.map((s) => ({ ...s, field_ownership: null })),
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(
      await screen.findByText('Field % fills in once a draft you loaded has finished.'),
    ).toBeInTheDocument()
  })

  it('shows which open slot each suggestion would fill', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const [, smith, , hurts] = within(table).getAllByRole('row')
    expect(within(smith).getAllByRole('cell')[0]).toHaveTextContent('WR')
    expect(within(hurts).getAllByRole('cell')[0]).toHaveTextContent('QB')
  })

  it('filters the suggestions by position', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))
    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const positions = screen.getByRole('group', { name: 'Position' })
    fireEvent.click(within(positions).getByRole('button', { name: 'QB' }))

    expect(within(positions).getByRole('button', { name: 'QB' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(table).toHaveTextContent('Jalen Hurts')
    expect(table).not.toHaveTextContent('DeVonta Smith')
  })

  it('filters Underdog suggestions by W/T, and falls back to All from a DraftKings filter', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))
    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const positions = screen.getByRole('group', { name: 'Position' })
    fireEvent.click(within(positions).getByRole('button', { name: 'WR' }))
    fireEvent.change(screen.getByLabelText('Site'), { target: { value: 'Underdog' } })

    expect(within(positions).queryByRole('button', { name: 'WR' })).not.toBeInTheDocument()
    expect(within(positions).getByRole('button', { name: 'All' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(table).toHaveTextContent('Jalen Hurts')
    fireEvent.click(within(positions).getByRole('button', { name: 'W/T' }))
    expect(table).toHaveTextContent('DeVonta Smith')
    expect(table).not.toHaveTextContent('Jalen Hurts')
  })

  it('tells the page about the roster once suggestions load', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))
    const onRoster = vi.fn()

    render(<DraftHelper excluded={[]} onRoster={onRoster} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    await waitFor(() => expect(onRoster).toHaveBeenCalledWith(RESPONSE.roster))
  })

  it('marks the stack team in my team', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    expect(await screen.findByText('Stacking KC')).toBeInTheDocument()
  })

  it('puts my team above the suggested picks', async () => {
    stubSuggestions(async () => Response.json(RESPONSE))

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const team = await screen.findByRole('table', { name: 'My team' })
    const suggestions = screen.getByRole('table', { name: 'Suggested picks' })
    const section = screen.getByRole('region', { name: /Suggested picks/ })
    expect(section).toContainElement(team)
    expect(
      team.compareDocumentPosition(suggestions) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
  })
})

describe('reasons under the top suggestions', () => {
  const parts = {
    value: 0.5,
    combo: 0,
    open_pair: 0,
    wild_card: 0,
    points: 0,
    pod: 0,
    upside: 0,
    bye_factor: 1,
    wait_factor: 1,
    overlap_factor: 1,
  }

  beforeEach(() => {
    localStorage.clear()
  })

  it('explains the top three by score, skipping capped players, in any sort order', async () => {
    const [smith] = RESPONSE.suggestions
    const named = (name: string, adp: number, capped: string | null = null) => ({
      ...smith,
      name,
      adp,
      capped,
      availability: 0.3,
      parts,
    })
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        suggestions: [
          named('Capped', 1, 'Already 2 WR (max 2)'),
          named('First', 40),
          named('Second', 30),
          named('Third', 20),
          named('Fourth', 10),
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    const explained = () => {
      const rows = within(table).getAllByRole('row')
      return rows
        .filter((row) => row.classList.contains('suggestion-summary'))
        .map((row) => rows[rows.indexOf(row) - 1].querySelector('.suggestion-name')?.textContent)
    }
    expect(explained()).toEqual(['First', 'Second', 'Third'])
    fireEvent.click(within(table).getByRole('button', { name: 'ADP' }))
    expect(explained()).toEqual(['Third', 'Second', 'First'])
  })
})

describe('teams that could meet early', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('shows the round 1 and round 2 odds against your teams, leaving out unlikely ones', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        suggestions: [
          {
            ...smith,
            second_bye: { team: 'BUF', odds: 0.08 },
            clashes: [
              { team: 'GB', wild_card: 0.4, divisional: 0.02 },
              { team: 'SEA', wild_card: 0.01, divisional: 0.22 },
            ],
            parts: {
              value: 0.5,
              combo: 0,
              open_pair: 0,
              wild_card: 0,
              points: 0,
              pod: 0,
              upside: 0,
              bye_factor: 1,
              wait_factor: 1,
              clash_factor: 0.7,
              second_bye_factor: 0.94,
              overlap_factor: 1,
            },
          },
          hurts,
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const why = await screen.findByText(/in round 1, and one goes home/)
    expect(why).toHaveTextContent(
      'PHI could play your GB 40% in round 1, and one goes home: score × 0.70',
    )
    expect(why).toHaveTextContent('PHI could play your SEA 22% in round 2')
    expect(why).toHaveTextContent(
      'PHI and your BUF both have a bye in 8% of playoffs, and neither scores in round 1: score × 0.94',
    )
    expect(
      screen.getByText(/Held back because PHI is 40% likely to play your GB in round 1/),
    ).toBeInTheDocument()
  })
})

describe('ADP trend', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('shows, explains and sorts by how far each ADP moved', async () => {
    const [smith, hurts] = RESPONSE.suggestions
    const trend = (from: number, to: number) => ({
      rise: from - to,
      last_rise: from - to,
      history: [
        { taken_at: '2026-12-15T18:00:00Z', adp: from },
        { taken_at: '2026-12-28T18:00:00Z', adp: to },
      ],
    })
    stubSuggestions(async () =>
      Response.json({
        ...RESPONSE,
        suggestions: [
          { ...smith, adp_trend: trend(27.3, 47) },
          { ...hurts, adp_trend: trend(33, 11.5) },
          { ...smith, name: 'New Player', adp_trend: null },
        ],
      }),
    )

    render(<DraftHelper excluded={[]} />)
    fillDraft('Patrick Mahomes')
    fireEvent.click(screen.getByRole('button', { name: 'Suggest picks' }))

    const table = await screen.findByRole('table', { name: 'Suggested picks' })
    expect(within(table).getByText('▼ 19.7')).toBeInTheDocument()
    expect(within(table).getByText('▲ 21.5')).toBeInTheDocument()
    expect(
      within(table).getByText(/ADP falling, 27\.3 \(Dec 15\) → 47\.0 \(Dec 28\)/),
    ).toBeVisible()

    fireEvent.click(within(table).getByRole('button', { name: 'Trend' }))
    const names = [...table.querySelectorAll('.suggestion-name')].map((name) => name.textContent)
    expect(names).toEqual(['Jalen Hurts', 'DeVonta Smith', 'New Player'])
  })
})
