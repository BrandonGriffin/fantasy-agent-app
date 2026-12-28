import type { ScoreParts, Suggestion } from './types'

const PLUSES_SHOWN = 2
const MIN_LEAD = 0.02
const MINUS_BELOW = 0.85
const PROBABLY_GONE = 0.1

type Plus = 'value' | 'stack' | 'wildCard' | 'points' | 'pod' | 'upside'

const SCORING: readonly Plus[] = ['points', 'upside']

export interface ReasonContext {
  laterPick: string
  advancing: number
}

function pluses(parts: ScoreParts): Record<Plus, number> {
  return {
    value: parts.value,
    stack: parts.combo + parts.open_pair,
    wildCard: parts.wild_card,
    points: parts.points,
    pod: parts.pod,
    upside: parts.upside,
  }
}

function percent(share: number): string {
  return `${Math.round(share * 100)}%`
}

function stackText({ impacts, parts }: Suggestion): string | null {
  const starting = parts !== undefined && parts.open_pair > parts.combo
  const impact = (starting && impacts.find(({ open }) => open)) || impacts[0]
  if (!impact) return null
  const stack = `${impact.main}–${impact.secondary} stack`
  const missing = impact.rosters === 0 ? " you don't have yet" : ''
  if (impact.ideal) return `Gives you both QBs in your ${stack}`
  if (impact.need_after === 0) return `Completes a ${stack}${missing}`
  if (impact.open) return `Starts a ${stack}${missing}`
  return `Builds your ${stack} (${impact.need_after} more to finish it)`
}

function plusText(
  plus: Plus,
  suggestion: Suggestion,
  best: boolean,
  { advancing }: ReasonContext,
): string | null {
  const { simulation, adp, wild_card_gain } = suggestion
  switch (plus) {
    case 'value':
      if (!adp) return 'High value on your sheet, but he has no ADP to back it up'
      return best ? 'Best player left by ADP' : `Strong by ADP (${adp.toFixed(1)})`
    case 'stack':
      return stackText(suggestion)
    case 'wildCard':
      return wild_card_gain > 1
        ? `Fills ${wild_card_gain} open Wild Card starting spots`
        : 'Fills an open Wild Card starting spot'
    case 'points': {
      if (!simulation) return null
      const points = `(+${simulation.points.toFixed(0)})`
      return best
        ? `Adds the most points to your lineup ${points}`
        : `Adds a lot of points to your lineup ${points}`
    }
    case 'pod': {
      if (simulation?.pod_win == null) return null
      const chance =
        advancing > 1 ? `chance to finish top ${advancing} in your pod` : 'pod win chance'
      return `${best ? 'Best' : 'Strong'} ${chance} (${percent(simulation.pod_win)})`
    }
    case 'upside': {
      if (simulation?.tail_points === undefined) return null
      const { points, tail_points } = simulation
      return `${best ? 'Most' : 'Big'} upside: +${tail_points.toFixed(0)} points in your best playoffs, +${points.toFixed(0)} on average`
    }
  }
}

function clashText({ nfl_team, clashes = [] }: Suggestion): string {
  const [likeliest] = clashes
  if (!likeliest) return `${nfl_team} could play one of your teams in round 1`
  return `${nfl_team} is ${percent(likeliest.wild_card)} likely to play your ${likeliest.team} in round 1`
}

function secondByeText({ nfl_team, second_bye }: Suggestion): string {
  if (!second_bye) return `${nfl_team} could be your second bye team`
  return `${nfl_team} and your ${second_bye.team} are ${percent(second_bye.odds)} likely to both have a bye`
}

function minusText(suggestion: Suggestion, { laterPick }: ReasonContext): string | null {
  const { parts, availability, nfl_team, teammates = 0, teams = 0 } = suggestion
  if (!parts) return null
  const nextPick = laterPick ? `at pick ${laterPick}` : 'at your next pick'
  const minuses: [number, string][] = [
    [parts.wait_factor, `he's ${percent(availability ?? 0)} likely to still be there ${nextPick}`],
    [parts.bye_factor, 'you already have plenty of bye-week players'],
    [suggestion.stack_factor ?? 1, `you already have ${teammates} ${nfl_team} players`],
    [suggestion.team_factor ?? 1, `${nfl_team} would be your team number ${teams + 1}`],
    [parts.clash_factor ?? 1, clashText(suggestion)],
    [parts.second_bye_factor ?? 1, secondByeText(suggestion)],
    [parts.trend_factor ?? 1, 'his ADP has been falling'],
    [parts.overlap_factor, `your other drafts already lean on ${nfl_team}`],
  ]
  const [factor, text] = minuses.reduce((worst, minus) => (minus[0] < worst[0] ? minus : worst))
  if (factor < MINUS_BELOW) return `Held back because ${text}`
  if (availability != null && availability <= PROBABLY_GONE) {
    return `Probably gone by your next pick (${percent(availability)} likely to be there)`
  }
  return null
}

/** Why a player ranks where he does, in plain words: the terms of his score furthest above
 * the average suggestion's, then whatever held it back most. Points and upside read alike,
 * so only the bigger of the two is named. */
export function topReason(
  suggestion: Suggestion,
  suggestions: readonly Suggestion[],
  context: ReasonContext,
): string | null {
  if (!suggestion.parts) return null
  const mine = pluses(suggestion.parts)
  const field = suggestions.flatMap(({ parts, capped }) =>
    parts && capped === null ? [pluses(parts)] : [],
  )
  const ranked = (Object.keys(mine) as Plus[])
    .filter((plus) => mine[plus] > 0)
    .map((plus) => {
      const others = field.map((parts) => parts[plus])
      const average = others.reduce((total, part) => total + part, 0) / others.length
      return { plus, lead: mine[plus] - average, best: mine[plus] >= Math.max(...others) }
    })
    .sort((a, b) => b.lead - a.lead)
  const ahead = ranked.filter(({ lead }) => lead > MIN_LEAD)
  const scoring = ahead.find(({ plus }) => SCORING.includes(plus))
  const leading = ahead
    .filter((term) => term === scoring || !SCORING.includes(term.plus))
    .slice(0, PLUSES_SHOWN)
  const texts = leading
    .map(({ plus, best }) => plusText(plus, suggestion, best, context))
    .filter((text) => text !== null)
  if (texts.length === 0) texts.push('Solid all around, with no single standout')
  const minus = minusText(suggestion, context)
  const sentences = minus ? [...texts, minus] : texts
  return `${sentences.join('. ')}.`
}
