import { request } from '../playoff/api'
import type { AdvancementResult, LeaderboardDashboard, SyncStatus, TopWeeksResponse } from './types'

export async function fetchDashboard(): Promise<LeaderboardDashboard> {
  const response = await request('/best-ball/leaderboards/dashboard')
  return (await response.json()) as LeaderboardDashboard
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
