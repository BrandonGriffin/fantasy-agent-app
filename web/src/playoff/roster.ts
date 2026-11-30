import type { RosterGrid } from './types'

export function stackTeams(roster: RosterGrid): string[] {
  return [
    ...new Set(
      roster.rows
        .filter((row) => row.slot === 'QB')
        .flatMap((row) => row.players.map((player) => player.nfl_team)),
    ),
  ]
}
