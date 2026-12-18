import { request } from '../playoff/api'
import type {
  AdvancementResult,
  DraftersBoard,
  DraftersImport,
  LeaderboardDashboard,
  RoundBoard,
  SyncStatus,
  TopWeeksResponse,
  UnderdogBoard,
  UnderdogImport,
} from './types'

export async function fetchDashboard(): Promise<LeaderboardDashboard> {
  const response = await request('/best-ball/leaderboards/dashboard')
  return (await response.json()) as LeaderboardDashboard
}

export async function fetchRound(round: number): Promise<RoundBoard> {
  const response = await request(`/best-ball/leaderboards/round/${round}`)
  return (await response.json()) as RoundBoard
}

export async function fetchTopWeeks(mine: boolean): Promise<TopWeeksResponse> {
  const params = new URLSearchParams({ limit: '10', mine: String(mine) })
  const response = await request(`/best-ball/leaderboards/top-weeks?${params}`)
  return (await response.json()) as TopWeeksResponse
}

export async function fetchSyncStatus(): Promise<SyncStatus> {
  const response = await request('/best-ball/leaderboards/sync')
  return (await response.json()) as SyncStatus
}

export async function startSync(): Promise<SyncStatus> {
  const response = await request('/best-ball/leaderboards/sync', { method: 'POST' })
  return (await response.json()) as SyncStatus
}

export async function markAdvancement(): Promise<AdvancementResult> {
  const response = await request('/best-ball/leaderboards/advancement', { method: 'POST' })
  return (await response.json()) as AdvancementResult
}

export async function fetchDrafters(): Promise<DraftersBoard> {
  const response = await request('/best-ball/leaderboards/drafters')
  return (await response.json()) as DraftersBoard
}

export async function importDrafters(text: string): Promise<DraftersImport> {
  const response = await request('/best-ball/leaderboards/drafters', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  })
  return (await response.json()) as DraftersImport
}

export async function fetchUnderdog(): Promise<UnderdogBoard> {
  const response = await request('/best-ball/leaderboards/underdog')
  return (await response.json()) as UnderdogBoard
}

export async function importUnderdog(text: string): Promise<UnderdogImport> {
  const response = await request('/best-ball/leaderboards/underdog', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  })
  return (await response.json()) as UnderdogImport
}
