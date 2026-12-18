import { FINISHED_TOURNAMENTS, orderedLabel, TOURNAMENT_ORDER } from './tournamentOrder'
import type { CardStatus, LeagueCard, OddsPoint } from './types'

export type SortMode = 'odds' | 'points' | 'movers' | 'gaining' | 'risers' | 'scorers' | 'tight'

export const LOOKBACKS = [2, 3, 4, 6, 8]
export const DEFAULT_LOOKBACK = 4
export const STATUSES: CardStatus[] = ['safe', 'at_risk', 'within_reach', 'out']
export const STATUS_LABELS: Record<CardStatus, string> = {
  safe: 'Safe',
  at_risk: 'At risk',
  within_reach: 'Within reach',
  out: 'Out',
}

const WATCH_LIST_SIZE = 5
const WATCH_MIN_ODDS = 0.05
const SMALL_LEAGUE = 6

export interface Form {
  weeks: number
  gainedOnCutoff: number | null
  vsLeaguePerWeek: number | null
  vsSeasonPerWeek: number | null
}

export interface OddsChange {
  change: number
  weeks: number
}

export function shortName(contestName: string): string {
  return contestName
    .replace(/^NFL Best Ball\s+/, '')
    .replace(/\s*\(Early Bird Tournament\)$/, ' (Early Bird)')
    .replace(/\s*\(Tournament\)$/, '')
}

function mean(values: number[]): number | null {
  return values.length > 0 ? values.reduce((sum, value) => sum + value, 0) / values.length : null
}

function played(card: LeagueCard) {
  return card.weeks.filter((week) => week.points !== null)
}

export function form(card: LeagueCard, lookback: number): Form | null {
  const all = played(card)
  const recent = all.slice(-lookback)
  if (recent.length === 0) return null
  const mine = recent.map((week) => week.points as number)
  const cutoff = recent.map((week) => week.cutoff_points)
  const league = recent.map((week) => week.league_average)
  const recentMean = mean(mine) as number
  const leagueMean = league.every((value) => value !== null) ? mean(league as number[]) : null
  return {
    weeks: recent.length,
    gainedOnCutoff: cutoff.every((value) => value !== null)
      ? mine.reduce((sum, points, index) => sum + points - (cutoff[index] as number), 0)
      : null,
    vsLeaguePerWeek: leagueMean === null ? null : recentMean - leagueMean,
    vsSeasonPerWeek: recentMean - (mean(all.map((week) => week.points as number)) as number),
  }
}

export function oddsChangeOver(history: OddsPoint[], weeks: number): OddsChange | null {
  if (history.length < 2) return null
  const latest = history[history.length - 1]
  const start = history.find((point) => point.week >= latest.week - weeks)
  if (!start || start === latest) return null
  return { change: latest.odds - start.odds, weeks: latest.week - start.week }
}

export function lastWeekChange(history: OddsPoint[]): { week: number; change: number } | null {
  if (history.length < 2) return null
  const [previous, latest] = history.slice(-2)
  if (latest.week !== previous.week + 1) return null
  return { week: latest.week, change: latest.odds - previous.odds }
}

function sumRecent(values: (number | null)[], lookback: number): number | null {
  const recent = values.slice(-lookback).filter((value): value is number => value !== null)
  return recent.length > 0 ? recent.reduce((sum, value) => sum + value, 0) : null
}

const LAST = Number.NEGATIVE_INFINITY

type Key = (card: LeagueCard, lookback: number) => number

const SORT_KEYS: Record<SortMode, Key> = {
  odds: (card) => (card.advance_odds ?? -1) * 1e6 + card.margin,
  points: (card) => card.points,
  movers: (card, lookback) => {
    const change = oddsChangeOver(card.odds_history, lookback)
    return change ? Math.abs(change.change) : LAST
  },
  gaining: (card, lookback) => form(card, lookback)?.gainedOnCutoff ?? LAST,
  risers: (card, lookback) => {
    const ranks = sumRecent(
      card.weeks.map((week) => week.rank),
      lookback,
    )
    return ranks === null ? LAST : -ranks
  },
  scorers: (card, lookback) =>
    sumRecent(
      card.weeks.map((week) => week.points),
      lookback,
    ) ?? LAST,
  tight: (card) => -Math.abs(card.margin),
}

export const SORT_LABELS: Record<SortMode, string> = {
  odds: 'Advance %',
  points: 'Points',
  movers: 'Movers',
  gaining: 'Gaining',
  risers: 'Risers',
  scorers: 'Scorers',
  tight: 'Tight',
}

export function sortCards(cards: LeagueCard[], mode: SortMode, lookback: number): LeagueCard[] {
  const key = SORT_KEYS[mode]
  return cards
    .map((card) => ({ card, value: key(card, lookback) }))
    .sort((one, other) => other.value - one.value)
    .map(({ card }) => card)
}

export function latestWeek(cards: LeagueCard[]): number | null {
  const weeks = cards.flatMap((card) => card.weeks.map((week) => week.week))
  return weeks.length > 0 ? Math.max(...weeks) : null
}

export interface Summary {
  leagues: number
  advancing: number
  expected: number
  expectedChange: number | null
  wonLatestWeek: number
  winning: number
  winningLeagues: number
  statusCounts: Record<CardStatus, number>
  placeCounts: number[]
  scoreStats: { max: number; average: number; low: number }[] | null
}

export function summarize(cards: LeagueCard[]): Summary {
  const week = latestWeek(cards)
  const statusCounts = Object.fromEntries(STATUSES.map((status) => [status, 0])) as Record<
    CardStatus,
    number
  >
  const largest = Math.max(0, ...cards.map((card) => card.league_size))
  const placeCounts = Array.from({ length: largest }, () => 0)
  let changed = false
  let expectedChange = 0
  cards.forEach((card) => {
    statusCounts[card.status] += 1
    if (card.rank >= 1 && card.rank <= largest) placeCounts[card.rank - 1] += 1
    const change = lastWeekChange(card.odds_history)
    if (change) {
      changed = true
      expectedChange += change.change
    }
  })
  const scored = cards.filter((card) => card.league_size !== SMALL_LEAGUE)
  const stat = (values: number[]) => ({
    max: Math.max(...values),
    average: mean(values) as number,
    low: Math.min(...values),
  })
  return {
    leagues: cards.length,
    advancing: cards.filter((card) => card.rank <= card.advancing_spots).length,
    expected: cards.reduce((sum, card) => sum + (card.advance_odds ?? 0), 0),
    expectedChange: changed ? expectedChange : null,
    wonLatestWeek: cards.filter(
      (card) => card.weeks.find((entry) => entry.week === week)?.rank === 1,
    ).length,
    winning: cards.reduce((sum, card) => sum + card.prize_won, 0),
    winningLeagues: cards.filter((card) => card.prize_won > 0).length,
    statusCounts,
    placeCounts,
    scoreStats:
      scored.length > 0
        ? [
            stat(scored.map((card) => card.top_score)),
            stat(scored.map((card) => card.second_score)),
          ]
        : null,
  }
}

export function expectedByWeek(cards: LeagueCard[]): { week: number; expected: number }[] {
  const totals = new Map<number, number>()
  cards.forEach((card) =>
    card.odds_history.forEach((point) =>
      totals.set(point.week, (totals.get(point.week) ?? 0) + point.odds),
    ),
  )
  return [...totals.entries()]
    .sort(([one], [other]) => one - other)
    .map(([week, expected]) => ({ week, expected }))
}

export interface WatchRow {
  card: LeagueCard
  gained: number
  change: OddsChange | null
}

export function onesToWatch(cards: LeagueCard[], lookback: number): WatchRow[] {
  const rows: WatchRow[] = []
  cards.forEach((card) => {
    const gained = form(card, lookback)?.gainedOnCutoff
    if (card.rank <= card.advancing_spots || card.weeks_remaining === 0) return
    if (gained === null || gained === undefined || gained <= 0) return
    if (card.advance_odds === null || card.advance_odds < WATCH_MIN_ODDS) return
    rows.push({ card, gained, change: oddsChangeOver(card.odds_history, lookback) })
  })
  const points = (row: WatchRow) => (row.change ? Math.round(row.change.change * 100) : -100)
  return rows
    .sort((one, other) => points(other) - points(one) || other.gained - one.gained)
    .slice(0, WATCH_LIST_SIZE)
}

export interface Tournament {
  name: string
  label: string
  position: number | null
  entries: number
  advancing: number
}

export function tournaments(cards: LeagueCard[]): Tournament[] {
  const byName = new Map<string, Tournament>()
  cards.forEach((card) => {
    const ordered = orderedLabel(card.contest_name)
    const entry = byName.get(card.contest_name) ?? {
      name: card.contest_name,
      label: ordered?.label ?? shortName(card.contest_name),
      position: ordered?.position ?? null,
      entries: 0,
      advancing: 0,
    }
    entry.entries += 1
    if (card.rank <= card.advancing_spots) entry.advancing += 1
    byName.set(card.contest_name, entry)
  })
  const unlisted = Number.POSITIVE_INFINITY
  return [...byName.values()].sort(
    (one, other) =>
      (one.position ?? unlisted) - (other.position ?? unlisted) ||
      other.entries - one.entries ||
      one.name.localeCompare(other.name),
  )
}

export interface SheetRow {
  label: string
  advancing: number | null
}

export interface SiteTournament {
  site: string
  name: string
  advancing: number
  entries: number
  payouts: number
}

export interface SiteTotal {
  site: string
  advancing: number
  entries: number
  payouts: number
}

export function siteTotals(others: SiteTournament[]): SiteTotal[] {
  const totals = new Map<string, SiteTotal>()
  others.forEach(({ site, advancing, entries, payouts }) => {
    const total = totals.get(site) ?? { site, advancing: 0, entries: 0, payouts: 0 }
    totals.set(site, {
      site,
      advancing: total.advancing + advancing,
      entries: total.entries + entries,
      payouts: total.payouts + payouts,
    })
  })
  return [...totals.values()]
}

export function sheetRows(
  groups: Tournament[],
  others: Pick<SiteTournament, 'name' | 'advancing'>[],
): SheetRow[] {
  const counts = new Map<number, number>()
  const add = (position: number | null | undefined, advancing: number) => {
    if (position === null || position === undefined) return
    counts.set(position, (counts.get(position) ?? 0) + advancing)
  }
  groups.forEach((group) => add(group.position, group.advancing))
  others.forEach((tournament) => add(orderedLabel(tournament.name)?.position, tournament.advancing))
  return TOURNAMENT_ORDER.map((label, position) => ({
    label,
    advancing: counts.get(position) ?? (FINISHED_TOURNAMENTS.has(label) ? 0 : null),
  }))
}

export interface TournamentRow {
  key: string
  label: string
  advancing: number
  entries: number
}

export function tournamentRows(groups: Tournament[], others: SiteTournament[]): TournamentRow[] {
  const rows = [
    ...groups.map((group) => ({ ...group, key: group.name })),
    ...others.map((tournament) => {
      const ordered = orderedLabel(tournament.name)
      return {
        key: `${tournament.site}-${tournament.name}`,
        label: ordered?.label ?? tournament.name,
        position: ordered?.position ?? null,
        advancing: tournament.advancing,
        entries: tournament.entries,
      }
    }),
  ]
  const unlisted = Number.POSITIVE_INFINITY
  return rows
    .sort(
      (one, other) =>
        (one.position ?? unlisted) - (other.position ?? unlisted) ||
        one.label.localeCompare(other.label),
    )
    .map(({ key, label, advancing, entries }) => ({ key, label, advancing, entries }))
}

export function formatOdds(odds: number): string {
  if (odds > 0 && odds < 0.01) return '<1%'
  if (odds > 0.99 && odds < 1) return '>99%'
  return `${Math.round(odds * 100)}%`
}

export function formatOddsChange(change: number): string {
  const points = Math.round(Math.abs(change) * 100)
  if (points === 0) return '– 0'
  return `${change > 0 ? '▲' : '▼'} ${points}`
}

export function formatMoney(dollars: number): string {
  const cents = Math.round(dollars * 100) % 100 === 0 ? 0 : 2
  return dollars.toLocaleString('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: cents,
    maximumFractionDigits: cents,
  })
}

export function formatSigned(value: number, places = 1): string {
  return `${value >= 0 ? '+' : '−'}${Math.abs(value).toFixed(places)}`
}

export function changeClass(change: number, places = 2): string | undefined {
  if (Number(Math.abs(change).toFixed(places)) === 0) return undefined
  return change > 0 ? 'positive' : 'negative'
}

export function ordinal(place: number): string {
  const suffixes = ['th', 'st', 'nd', 'rd']
  const value = place % 100
  return `${place}${suffixes[(value - 20) % 10] ?? suffixes[value] ?? suffixes[0]}`
}

export function savedAt(iso: string): string {
  return new Date(iso).toLocaleString([], {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}
