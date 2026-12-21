import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import BoardPaste from './BoardPaste'
import type { BoardResponse } from './types'

const BOARD: BoardResponse = {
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
  next_pick: 3,
  my_upcoming_picks: [11, 14],
  unmatched: [],
  draft_id: null,
  saved: false,
  sheet: null,
}

function stubFetch(respond: () => Promise<Response>) {
  const fetch = vi.fn((_input: string, _init?: RequestInit) => respond())
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function paste(text: string) {
  fireEvent.change(screen.getByLabelText('Underdog draft board'), { target: { value: text } })
}

describe('BoardPaste', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('sends the board with your seat and hands back what it read', async () => {
    const fetch = stubFetch(async () => Response.json(BOARD))
    const onLoad = vi.fn()

    render(<BoardPaste onLoad={onLoad} />)
    paste('C. McCaffrey\n\n1\n\nRB - SF\n\nC. McCaffrey\n1.1')
    fireEvent.change(screen.getByLabelText('My seat'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('Teams advancing'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Read board' }))

    expect(
      await screen.findByText('2 picks read from 6 teams · next pick 3 · all matched'),
    ).toBeInTheDocument()
    const [url, init] = fetch.mock.calls[0]
    expect(url).toBe('/best-ball/playoff/board')
    expect(JSON.parse(String(init?.body))).toEqual({
      text: 'C. McCaffrey\n\n1\n\nRB - SF\n\nC. McCaffrey\n1.1',
      seat: 2,
      advancing: 2,
    })
    expect(onLoad).toHaveBeenCalledWith(BOARD, { seat: 2, advancing: 2 })
  })

  it('names the picks it couldn’t match', async () => {
    stubFetch(async () => Response.json({ ...BOARD, unmatched: ['N. Singleton'] }))

    render(<BoardPaste onLoad={vi.fn()} />)
    paste('board')
    fireEvent.click(screen.getByRole('button', { name: 'Read board' }))

    expect(await screen.findByText(/not on the ADP tab: N\. Singleton/)).toBeInTheDocument()
  })

  it('remembers your seat and advancing spots', () => {
    const { unmount } = render(<BoardPaste onLoad={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('My seat'), { target: { value: '4' } })
    fireEvent.change(screen.getByLabelText('Teams advancing'), { target: { value: '2' } })
    unmount()

    render(<BoardPaste onLoad={vi.fn()} />)

    expect(screen.getByLabelText('My seat')).toHaveValue(4)
    expect(screen.getByLabelText('Teams advancing')).toHaveValue(2)
  })

  it('shows the API’s reason when the paste has no board', async () => {
    stubFetch(async () =>
      Response.json({ detail: 'No picks found: copy the whole draft board' }, { status: 422 }),
    )
    const onLoad = vi.fn()

    render(<BoardPaste onLoad={onLoad} />)
    paste('QB RB W/T')
    fireEvent.click(screen.getByRole('button', { name: 'Read board' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No picks found: copy the whole draft board',
    )
    expect(onLoad).not.toHaveBeenCalled()
  })

  it('sends the draft link, then says it saved the draft and filled the sheet', async () => {
    const link = 'https://app.underdogsports.com/draft/0a1b2c3d-0000-4000-8000-00000000abcd'
    const fetch = stubFetch(async () =>
      Response.json({
        ...BOARD,
        draft_id: '0a1b2c3d-0000-4000-8000-00000000abcd',
        saved: true,
        sheet: { sheet_row: 22, written: 3, error: null, draft_speed: null },
      }),
    )

    render(<BoardPaste onLoad={vi.fn()} />)
    paste('board')
    fireEvent.change(screen.getByLabelText('Draft link (optional)'), {
      target: { value: ` ${link} ` },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Read board' }))

    expect(
      await screen.findByText('Saved for draft history · Sheet: filled 3 cells at row 22'),
    ).toBeInTheDocument()
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toMatchObject({ draft_link: link })
  })

  it('says when the sheet couldn’t be updated', async () => {
    stubFetch(async () =>
      Response.json({
        ...BOARD,
        saved: true,
        sheet: {
          sheet_row: null,
          written: 0,
          error: 'every Rosters block is in use',
          draft_speed: null,
        },
      }),
    )
    const onLoad = vi.fn()

    render(<BoardPaste onLoad={onLoad} />)
    paste('board')
    fireEvent.click(screen.getByRole('button', { name: 'Read board' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Sheet not updated: every Rosters block is in use',
    )
    expect(screen.getByText('Saved for draft history')).toBeInTheDocument()
    expect(onLoad).toHaveBeenCalled()
  })

  it('reads the board as soon as you paste it, replacing what was in the box', async () => {
    const fetch = stubFetch(async () => Response.json(BOARD))
    const onLoad = vi.fn()

    render(<BoardPaste onLoad={onLoad} />)
    paste('an older board')
    fireEvent.paste(screen.getByLabelText('Underdog draft board'), {
      clipboardData: { getData: () => 'the new board' },
    })

    expect(
      await screen.findByText('2 picks read from 6 teams · next pick 3 · all matched'),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Underdog draft board')).toHaveValue('the new board')
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toMatchObject({
      text: 'the new board',
    })
    expect(onLoad).toHaveBeenCalledWith(BOARD, { seat: 1, advancing: 1 })
  })

  it('leaves a blank paste alone', () => {
    const fetch = stubFetch(async () => Response.json(BOARD))

    render(<BoardPaste onLoad={vi.fn()} />)
    fireEvent.paste(screen.getByLabelText('Underdog draft board'), {
      clipboardData: { getData: () => '  ' },
    })

    expect(fetch).not.toHaveBeenCalled()
  })
})
