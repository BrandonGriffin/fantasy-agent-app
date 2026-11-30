import type { RosterGrid } from './types'

interface MyTeamProps {
  roster: RosterGrid
}

function MyTeam({ roster }: MyTeamProps) {
  if (roster.teams.length === 0) return null
  return (
    <div className="my-team">
      <div className="combo-grid-scroll">
        <table className="my-team-grid">
          <caption>My team</caption>
          <thead>
            <tr>
              <th scope="col">Slot</th>
              {roster.teams.map((team) => (
                <th key={team} scope="col">
                  {team}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {roster.rows.map((row, index) => (
              <tr key={`${row.slot}-${index}`} className={row.players.length ? '' : 'my-team-open'}>
                <th scope="row">{row.slot}</th>
                {roster.teams.map((team) => (
                  <td key={team}>
                    {row.players
                      .filter((player) => player.nfl_team === team)
                      .map((player) => player.name)
                      .join(', ')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="my-team-needs">
        {roster.needs.length ? `Needs: ${roster.needs.join(', ')}` : 'Lineup filled'}
      </p>
    </div>
  )
}

export default MyTeam
