import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import RoundSection from './RoundSection'
import type { PodCard, RoundBoard } from './types'

function pod(overrides: Partial<PodCard> = {}): PodCard {
  return {
    contest_id: 202,
    contest_name: 'NFL Best Ball $50K Play-Action Round 2 (Round 2)',
    entry_name: 'C. McCaffrey, J. Smith-Njigba, S. Barkley',
    link: 'https://www.draftkings.com/contest/gamecenter/202',
    entrants: 6,
    rank: 2,
    points: 50.94,
    leader_points: 65.14,
    margin: -14.2,
    leading: false,
    minutes_remaining: 1038.7,
    max_minutes_remaining: 1200,
    fetched_at: '2026-12-18T02:00:00Z',
    teams: [
      { rank: 1, username: 'user01', points: 65.14, minutes_remaining: 1079, mine: false },
      { rank: 2, username: 'fixture-me', points: 50.94, minutes_remaining: 1038.7, mine: true },
    ],
    ...overrides,
  }
}

function board(pods: PodCard[]): RoundBoard {
  return { round: 2, fetched_at: '2026-12-18T02:00:00Z', pods }
}

describe('RoundSection', () => {
  it('shows a card per pod with my place, the margin and minutes left', () => {
    const leading = pod({
      contest_id: 303,
      contest_name: 'NFL Best Ball $20M Millionaire Round 2 (Round 2)',
      entry_name: null,
      link: 'https://www.draftkings.com/contest/gamecenter/303',
      entrants: 12,
      rank: 1,
      points: 80,
      leader_points: 80,
      margin: 10,
      leading: true,
      teams: [],
    })

    render(<RoundSection round={2} board={board([pod(), leading])} />)

    const section = screen.getByRole('region', { name: 'Round 2' })
    expect(section).toHaveTextContent('Leading 1 of 2 pods')
    const trailing = screen.getByRole('article', {
      name: 'C. McCaffrey, J. Smith-Njigba, S. Barkley',
    })
    expect(trailing).toHaveTextContent('$50K Play-Action Round 2')
    expect(trailing).not.toHaveTextContent('(Round 2)')
    expect(trailing).toHaveTextContent('Trailing')
    expect(trailing).toHaveTextContent('2nd of 6')
    expect(trailing).toHaveTextContent('50.94')
    expect(trailing).toHaveTextContent('14.2 behind 1st')
    expect(trailing).toHaveTextContent('1039 of 1200 PMR left')
    expect(
      within(trailing).getByRole('link', { name: 'C. McCaffrey, J. Smith-Njigba, S. Barkley' }),
    ).toHaveAttribute('href', 'https://www.draftkings.com/contest/gamecenter/202')
    const rows = within(trailing).getAllByRole('row').slice(1)
    expect(rows.map((row) => row.textContent)).toEqual(['1user0165.141079', '2You50.941039'])
    const ahead = screen.getByRole('article', { name: '$20M Millionaire Round 2' })
    expect(ahead).toHaveTextContent('Leading')
    expect(ahead).toHaveTextContent('10.0 ahead of 2nd')
  })

  it('says when no pod has live standings yet', () => {
    const empty = pod({
      rank: null,
      points: null,
      leader_points: null,
      margin: null,
      leading: null,
      minutes_remaining: null,
      max_minutes_remaining: null,
      fetched_at: null,
      teams: [],
    })

    render(<RoundSection round={2} board={{ ...board([empty]), fetched_at: null }} />)

    expect(screen.getByRole('region', { name: 'Round 2' })).toHaveTextContent(
      '1 pod. No live standings yet: sync from DraftKings.',
    )
    expect(screen.getByRole('article')).toHaveTextContent('No standings')
  })

  it('shows nothing outside a playoff round', () => {
    const { container } = render(<RoundSection round={2} board={null} />)
    render(<RoundSection round={2} board={board([])} />)

    expect(container).toBeEmptyDOMElement()
    expect(screen.queryByRole('region')).toBeNull()
  })
})
