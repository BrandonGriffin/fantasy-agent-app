import type {
  BoardResponse,
  DraftHistory,
  RoundPodResponse,
  SitePrices,
  DraftSpeed,
  DraftsResponse,
  LiveDraftResponse,
  PlayoffCombos,
  PlayoffOdds,
  SheetFill,
  SuggestionsRequest,
  SuggestionsResponse,
} from './types'

export class ApiError extends Error {}

async function errorDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json()
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      if (typeof body.detail === 'string') return body.detail
    }
  } catch {
    // Not JSON: fall back to the status code.
  }
  return `The API returned HTTP ${response.status}`
}

export async function request(input: string, init?: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = await fetch(input, init)
  } catch {
    throw new ApiError('Could not reach the API')
  }
  if (!response.ok) throw new ApiError(await errorDetail(response))
  return response
}

export async function fetchPlayoffCombos(excluded: readonly string[]): Promise<PlayoffCombos> {
  const params = new URLSearchParams(excluded.map((team) => ['exclude', team]))
  const query = params.size > 0 ? `?${params}` : ''
  const response = await request(`/best-ball/playoff/combos${query}`)
  return (await response.json()) as PlayoffCombos
}

export async function setDraftSpeed(contestKey: string, speed: DraftSpeed): Promise<SheetFill> {
  const response = await request(`/best-ball/drafts/${contestKey}/speed`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ speed }),
  })
  return (await response.json()) as SheetFill
}

export async function refreshPlayoffSheet(): Promise<void> {
  await request('/best-ball/playoff/refresh', { method: 'POST' })
}

export async function fetchPlayoffOdds(
  adjustments: Readonly<Record<string, number>> = {},
): Promise<PlayoffOdds> {
  const params = new URLSearchParams(
    Object.entries(adjustments).map(([team, points]) => ['adjust', `${team}:${points}`]),
  )
  const query = params.size > 0 ? `?${params}` : ''
  const response = await request(`/best-ball/playoff/odds${query}`)
  return (await response.json()) as PlayoffOdds
}

export async function refreshPlayoffOdds(): Promise<PlayoffOdds> {
  const response = await request('/best-ball/playoff/odds/refresh', { method: 'POST' })
  return (await response.json()) as PlayoffOdds
}

export async function fetchSitePrices(): Promise<SitePrices> {
  const response = await request('/best-ball/playoff/prices')
  return (await response.json()) as SitePrices
}

export async function fetchDraftHistory(): Promise<DraftHistory> {
  const response = await request('/best-ball/playoff/history')
  return (await response.json()) as DraftHistory
}

export async function saveRoundPod(
  contestKey: string,
  pod: { round: number; advancing: number; text: string },
): Promise<RoundPodResponse> {
  const response = await request(
    `/best-ball/playoff/history/${encodeURIComponent(contestKey)}/rounds`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(pod),
    },
  )
  return (await response.json()) as RoundPodResponse
}

export async function fetchSuggestions(body: SuggestionsRequest): Promise<SuggestionsResponse> {
  const response = await request('/best-ball/playoff/suggestions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return (await response.json()) as SuggestionsResponse
}

export interface BoardRead {
  text: string
  seat: number
  advancing: number
  draftLink: string
}

export async function readBoard({
  text,
  seat,
  advancing,
  draftLink,
}: BoardRead): Promise<BoardResponse> {
  const link = draftLink.trim()
  const response = await request('/best-ball/playoff/board', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, seat, advancing, ...(link ? { draft_link: link } : {}) }),
  })
  return (await response.json()) as BoardResponse
}

export async function fetchMyDrafts(): Promise<DraftsResponse> {
  const response = await request('/best-ball/drafts?live=true')
  return (await response.json()) as DraftsResponse
}

export async function fetchLiveDraft(
  contestKey: string,
  entryKey: string,
  name?: string,
  fee?: number,
): Promise<LiveDraftResponse> {
  const params = new URLSearchParams({ entry: entryKey, live: 'true' })
  if (name) params.set('name', name)
  if (fee !== undefined) params.set('fee', String(fee))
  const response = await request(`/best-ball/drafts/${encodeURIComponent(contestKey)}?${params}`)
  return (await response.json()) as LiveDraftResponse
}
