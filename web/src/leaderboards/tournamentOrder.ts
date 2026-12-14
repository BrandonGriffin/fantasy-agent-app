export const TOURNAMENT_ORDER = [
  '$100K Minicamp',
  '$500K PCMQ #1-5',
  '$500K PCMQ #6-10',
  '$500K PCMQ #11-15',
  '$500K PCMQ #16-20',
  '$500K PCMQ #21-25',
  '$500K PCMQ #41-45',
  '$500K PCMQ #46-50',
  '$500K PCMQ #51-55',
  '$3M KoD #1',
  '$3M KoD #2',
  '$3M KoD #5',
  '$3M KoD #6',
  '$3M KoD #7-8',
  '$3M KoD #9',
  '$3M KoD #10',
  '$25K Play-Action',
  '$50K Play-Action',
  '$50K Play-Action 2',
  '$100K Play-Action',
  '$300K Play-Action',
  '$400K Play-Action',
  '$500K Play-Action',
  '$1M Play-Action',
  '$150K Huddle',
  '$30K Tuddy',
  '$250K Chain-Mover',
  '$400K Chain-Mover',
  '$20M Millionaire',
  'UDFA',
  'UDFA 2',
  'UDFA 3',
  'The Corgi',
  'Frenchie 5',
  'The Little Board',
  'Frenchie Eliminator',
  'Pomeranian',
  'Puppy',
  'Puppy 2',
  '$3 Drafters Early Mini',
  '$5 Drafters Early Mini II',
]

export const FINISHED_TOURNAMENTS = new Set(['Frenchie Eliminator'])

export function tournamentKey(name: string): string {
  return name
    .toLowerCase()
    .replace(/^nfl best ball\s+/, '')
    .replace(/^the\s+/, '')
    .replace(/\[[^\]]*\]|\([^)]*\)/g, '')
    .replace(/king of the desert (double )?qualifier/, 'kod')
    .replace(/pocket cup mega qualifier/, 'pcmq')
    .replace(/play[\s-]action/, 'play-action')
    .replace(/\bii\b/, '2')
    .replace(/\s+/g, ' ')
    .trim()
}

const POSITIONS = new Map(TOURNAMENT_ORDER.map((label, index) => [tournamentKey(label), index]))

export function orderedLabel(contestName: string): { position: number; label: string } | null {
  const position = POSITIONS.get(tournamentKey(contestName))
  return position === undefined ? null : { position, label: TOURNAMENT_ORDER[position] }
}
