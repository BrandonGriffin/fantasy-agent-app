import {
  STATUS_LABELS,
  changeClass,
  form,
  formatMoney,
  formatOdds,
  formatOddsChange,
  formatSigned,
  lastWeekChange,
  oddsChangeOver,
  ordinal,
  shortName,
} from './stats'
import type { LeagueCard as Card } from './types'

interface LeagueCardProps {
  card: Card
  lookback: number
}

function WeekStrip({ card }: { card: Card }) {
  const odds = new Map(card.odds_history.map((point) => [point.week, point.odds]))
  if (card.weeks.length === 0) return null
  const columns = { gridTemplateColumns: `2.6rem repeat(${card.weeks.length}, minmax(0, 1fr))` }
  return (
    <div className="week-strip" style={columns} role="table" aria-label="Week by week">
      <div className="week-strip-row" role="row">
        <span role="rowheader">Wk</span>
        {card.weeks.map((week) => (
          <span key={week.week} role="cell">
            {week.week}
          </span>
        ))}
      </div>
      <div className="week-strip-row" role="row">
        <span role="rowheader">Rank</span>
        {card.weeks.map((week) => (
          <span
            key={week.week}
            role="cell"
            className={
              week.rank !== null && week.rank <= card.advancing_spots ? 'week-strip-top' : undefined
            }
          >
            {week.rank ?? '–'}
          </span>
        ))}
      </div>
      <div className="week-strip-row" role="row">
        <span role="rowheader">Pts</span>
        {card.weeks.map((week) => (
          <span key={week.week} role="cell">
            {week.points === null ? '–' : Math.round(week.points)}
          </span>
        ))}
      </div>
      <div className="week-strip-row" role="row">
        <span role="rowheader">Adv</span>
        {card.weeks.map((week) => {
          const value = odds.get(week.week)
          return (
            <span key={week.week} role="cell">
              {value === undefined ? '–' : formatOdds(value).replace('%', '')}
            </span>
          )
        })}
      </div>
    </div>
  )
}

function LeagueCard({ card, lookback }: LeagueCardProps) {
  const name = shortName(card.contest_name)
  const recent = form(card, lookback)
  const weekChange = lastWeekChange(card.odds_history)
  const longChange = oddsChangeOver(card.odds_history, lookback)
  const ahead = card.margin >= 0
  const headingId = `league-${card.league_id}`

  return (
    <article className={`league-card status-${card.status}`} aria-labelledby={headingId}>
      <header className="league-card-header">
        <h4 id={headingId}>
          <a href={card.link} target="_blank" rel="noopener noreferrer">
            {name}
          </a>
        </h4>
        <span className="league-status">{STATUS_LABELS[card.status]}</span>
      </header>
      {card.watched_opponents.length > 0 && (
        <p className="league-watched">{`With ${card.watched_opponents.join(', ')}`}</p>
      )}
      <dl className="league-standing">
        <div>
          <dt>You</dt>
          <dd>{`${ordinal(card.rank)} of ${card.league_size}`}</dd>
          <dd>{card.points.toFixed(2)}</dd>
        </div>
        <div>
          <dt>{ahead ? 'First out' : 'Last in'}</dt>
          <dd>{ordinal(card.cutoff_rank)}</dd>
          <dd>{card.cutoff_points.toFixed(2)}</dd>
        </div>
      </dl>
      <dl className="league-stats">
        <div>
          <dt>Advance</dt>
          <dd className="league-stat-value">
            {card.advance_odds === null ? '–' : formatOdds(card.advance_odds)}
          </dd>
          {(weekChange || longChange) && (
            <dd className="league-stat-sub">
              {weekChange && (
                <span className={changeClass(weekChange.change)}>
                  {`${formatOddsChange(weekChange.change)} wk ${weekChange.week}`}
                </span>
              )}
              {longChange && longChange.weeks > 1 && (
                <span className={changeClass(longChange.change)}>
                  {`${formatOddsChange(longChange.change)} ${longChange.weeks} wk`}
                </span>
              )}
            </dd>
          )}
        </div>
        <div>
          <dt>{ahead ? 'Cushion' : 'Behind'}</dt>
          <dd className={`league-stat-value ${ahead ? 'positive' : 'negative'}`}>
            {formatSigned(card.margin)}
          </dd>
          {card.weeks_remaining !== null && (
            <dd className="league-stat-sub">
              {card.weeks_remaining === 0
                ? 'Final'
                : `${ahead ? 'Cushion' : 'Need'} ${(Math.abs(card.margin) / card.weeks_remaining).toFixed(1)}/wk, ${card.weeks_remaining} left`}
            </dd>
          )}
        </div>
        {recent && (
          <div>
            <dt>{`Last ${recent.weeks} wk`}</dt>
            {recent.gainedOnCutoff !== null && (
              <dd
                className={`league-stat-value ${recent.gainedOnCutoff >= 0 ? 'positive' : 'negative'}`}
              >
                {formatSigned(recent.gainedOnCutoff)}
              </dd>
            )}
            <dd className="league-stat-sub">
              {recent.gainedOnCutoff !== null && <span>on the cutoff</span>}
              {recent.vsLeaguePerWeek !== null && (
                <span className={recent.vsLeaguePerWeek >= 0 ? 'positive' : 'negative'}>
                  {`${formatSigned(recent.vsLeaguePerWeek)}/wk vs league`}
                </span>
              )}
              {recent.vsSeasonPerWeek !== null && (
                <span className={recent.vsSeasonPerWeek >= 0 ? 'positive' : 'negative'}>
                  {`${formatSigned(recent.vsSeasonPerWeek)}/wk vs season`}
                </span>
              )}
            </dd>
          </div>
        )}
        {card.prize_won > 0 && (
          <div>
            <dt>Winning</dt>
            <dd className="league-stat-value">{formatMoney(card.prize_won)}</dd>
            <dd className="league-stat-sub">if it ended now</dd>
          </div>
        )}
        {card.minutes_remaining !== null && card.minutes_remaining > 0 && (
          <div>
            <dt>Left to play</dt>
            <dd className="league-stat-value">{`~${Math.round(card.minutes_remaining / 60)}`}</dd>
            <dd className="league-stat-sub">players</dd>
          </div>
        )}
      </dl>
      <WeekStrip card={card} />
    </article>
  )
}

export default LeagueCard
