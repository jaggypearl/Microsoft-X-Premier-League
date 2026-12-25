// Changing a line-up by hand. The server checks the result again.

import type { Lineup, Player, Squads } from '../types'

type Squad = Map<string, Player>
type Group = 'xi' | 'bench' | 'reserve'

const groupOf = (lineup: Lineup, id: string): Group =>
  lineup.starting_xi.includes(id) ? 'xi' : lineup.bench.includes(id) ? 'bench' : 'reserve'

/** Starters only change places with players of their own position, because each place in a formation belongs to one. */
export function canSwap(lineup: Lineup, squad: Squad, a: string, b: string): boolean {
  if (a === b) return false
  const [from, to] = [groupOf(lineup, a), groupOf(lineup, b)]
  if (from === 'xi' || to === 'xi') return squad.get(a)!.position === squad.get(b)!.position
  return from !== to
}

export function swap(lineup: Lineup, a: string, b: string): Lineup {
  const change = (id: string) => (id === a ? b : id === b ? a : id)
  return { ...lineup, starting_xi: lineup.starting_xi.map(change), bench: lineup.bench.map(change) }
}

/** Keeps as many starters as fit, then fills up from the bench and the reserves. Null if the squad is too small. */
export function withFormation(lineup: Lineup, squad: Squad, formations: Squads['formations'], formation: string): Lineup | null {
  const queue = [...new Set([...lineup.starting_xi, ...lineup.bench, ...squad.keys()])]
  const slots = Object.entries({ GK: 1, ...formations[formation] })
  const starting_xi = slots.flatMap(([position, count]) => queue.filter(id => squad.get(id)!.position === position).slice(0, count))
  if (starting_xi.length !== 11) return null
  const left = [...lineup.bench, ...lineup.starting_xi].filter(id => !starting_xi.includes(id))
  return { formation, starting_xi, bench: left.slice(0, lineup.bench.length) }
}
