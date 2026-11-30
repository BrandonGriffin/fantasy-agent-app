import { request } from '../playoff/api'
import type { LeaderboardDashboard, TopWeeksResponse } from './types'

export async function fetchDashboard(): Promise<LeaderboardDashboard> {
  const response = await request('/best-ball/leaderboards/dashboard')
  return (await response.json()) as LeaderboardDashboard
}

export async function fetchTopWeeks(mine: boolean): Promise<TopWeeksResponse> {
  const params = new URLSearchParams({ limit: '10', mine: String(mine) })
  const response = await request(`/best-ball/leaderboards/top-weeks?${params}`)
  return (await response.json()) as TopWeeksResponse
}
