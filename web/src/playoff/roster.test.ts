import { describe, expect, it } from 'vitest'
import { stackTeams } from './roster'

describe('stackTeams', () => {
  it('is the NFL teams of the quarterbacks drafted', () => {
    const qb = (name: string, nfl_team: string) => ({ name, position: 'QB', nfl_team })

    expect(
      stackTeams({
        teams: ['KC', 'PHI', 'SF'],
        rows: [
          { slot: 'QB', players: [qb('Patrick Mahomes', 'KC'), qb('Jalen Hurts', 'PHI')] },
          {
            slot: 'RB',
            players: [{ name: 'Christian McCaffrey', position: 'RB', nfl_team: 'SF' }],
          },
        ],
        needs: [],
      }),
    ).toEqual(['KC', 'PHI'])
  })

  it('is empty before a quarterback is drafted', () => {
    expect(stackTeams({ teams: [], rows: [{ slot: 'QB', players: [] }], needs: ['QB'] })).toEqual(
      [],
    )
  })
})
