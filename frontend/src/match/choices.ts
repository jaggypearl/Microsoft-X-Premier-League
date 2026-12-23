// Which kits are worn, and sensible suggestions.

import { KITS } from '../data/kits'
import { CLASH, difference, type Kit } from '../pixel/kit'
import type { Side } from '../types'

export interface Choice { outfield: number; keeper: number }
export type Choices = Record<Side, Choice>

export const looksFor = (teams: Record<Side, string>, choices: Choices) => {
  const look = (side: Side) => ({ kit: KITS[teams[side]].outfield[choices[side].outfield], keeper: KITS[teams[side]].keeper[choices[side].keeper] })
  return { home: look('home'), away: look('away') }
}

/**
 * The best combination of the 81 possible: first no look-alikes, then the home side in its home kit, then the earlier
 * kits, then colours a source confirms. The two keepers may match, since they stand at opposite ends.
 */
export function defaultChoices(home: string, away: string): Choices {
  const [h, a] = [KITS[home], KITS[away]]
  let best: { cost: number; choices: Choices } | null = null
  const tooClose = (x: Kit, y: Kit) => Math.max(0, CLASH - difference(x, y)) * 10
  h.outfield.forEach((homeKit, i) => a.outfield.forEach((awayKit, j) => {
    const shirts = tooClose(homeKit, awayKit) * 3 + i * 100 + j * 8
    const keeper = (kits: Kit[]) => kits
      .map((kit, index) => ({ index, cost: tooClose(kit, homeKit) + tooClose(kit, awayKit) + index + (kit.note ? 4 : 0) }))
      .reduce((x, y) => (y.cost < x.cost ? y : x))
    const [homeKeeper, awayKeeper] = [keeper(h.keeper), keeper(a.keeper)]
    const cost = shirts + homeKeeper.cost + awayKeeper.cost
    if (!best || cost < best.cost)
      best = { cost, choices: { home: { outfield: i, keeper: homeKeeper.index }, away: { outfield: j, keeper: awayKeeper.index } } }
  }))
  return best!.choices
}

export const randomSeed = () => 1 + Math.floor(Math.random() * 999_999)
