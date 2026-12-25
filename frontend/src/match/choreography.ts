// Turns events into movement. The ball and the players named in an event are where the event says, when it says.
// Everyone else is an estimate: their formation place, shifted with the ball. It affects nothing but the drawing.
//
// Every position is a pure function of time, so pausing, jumping and replaying always show the same picture.

import type { Bundle, MatchEvent, Player, Point, Side } from '../types'
import { lastAt, type TimedEvent, type Timeline } from './timeline'

/** A place on the whole pitch: u 0-100 left to right on screen, v 0-100 top to bottom. */
export interface Place { u: number; v: number }
export interface Actor extends Place { player: Player; side: Side; moving: boolean; faceLeft: boolean }
export interface Ball extends Place { height: number }

interface Anchor extends Place { t: number; hold: boolean }
interface Slot { side: Side; line: Player['position']; depth: number; lane: number; spells: { t: number; player: Player }[] }
interface BallStep extends Place { t: number; flight: number; to: Place | null; lift: number }

const SETTLE = 7        // seconds a player needs to drift between an event and the formation
const WALK = 14         // seconds a substitute needs to come on
const lerp = (a: number, b: number, k: number) => a + (b - a) * k
const clamp = (x: number, low: number, high: number) => Math.min(high, Math.max(low, x))
const smooth = (x: number) => { const k = clamp(x, 0, 1); return k * k * (3 - 2 * k) }

/** A repeatable pseudo-random number 0-1 for decoration. */
export function hash(n: number): number {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453
  return x - Math.floor(x)
}

const LANES: Record<string, Partial<Record<Player['position'], [number, number][]>>> = {
  '4-3-3': { DEF: [[2, 13], [-2, 38], [-2, 62], [2, 87]], MID: [[2, 27], [-5, 50], [2, 73]], FWD: [[-3, 17], [4, 50], [-3, 83]] },
  '4-2-3-1': { DEF: [[2, 13], [-2, 38], [-2, 62], [2, 87]], MID: [[-9, 37], [-9, 63], [9, 18], [7, 50], [9, 82]], FWD: [[3, 50]] },
}

/** [depth, lane] for each player of a line: lane 0-100 runs from the team's left to its right. */
export function lanesFor(formation: string, line: Player['position'], count: number): [number, number][] {
  const known = LANES[formation]?.[line]
  if (known?.length === count) return known
  return Array.from({ length: count }, (_, i) => [0, ((i + 1) * 100) / (count + 1)])
}

export class Choreography {
  readonly slots: Slot[]
  readonly awayId: string
  private steps: BallStep[] = []
  private anchors = new Map<string, Anchor[]>()
  private kickoffs: number[]
  private goals: TimedEvent[]
  private owners: { t: number; side: Side }[] = []
  private players = new Map<string, { player: Player; side: Side }>()

  constructor(bundle: Bundle, private timeline: Timeline) {
    const sheets = { home: bundle.metadata.home_team, away: bundle.metadata.away_team }
    this.awayId = sheets.away.team_id
    for (const side of ['home', 'away'] as const)
      for (const player of [...sheets[side].starting_xi, ...sheets[side].bench]) this.players.set(player.player_id, { player, side })
    this.slots = (['home', 'away'] as const).flatMap(side => {
      const sheet = sheets[side]
      return (['GK', 'DEF', 'MID', 'FWD'] as const).flatMap(line => {
        const group = sheet.starting_xi.filter(p => p.position === line)
        const lanes = lanesFor(sheet.formation, line, group.length)
        return group.map((player, i): Slot => ({ side, line, depth: lanes[i][0], lane: lanes[i][1], spells: [{ t: -1, player }] }))
      })
    })
    const restarts = timeline.events.filter(({ event }) =>
      event.event_type.endsWith('kickoff') || event.details.cause === 'kickoff_after_goal')
    this.kickoffs = restarts.map(({ t }) => t)
    this.goals = timeline.events.filter(({ event }) => event.event_type === 'goal')
    timeline.events.forEach((timed, index) => this.stage(timed, index))
  }

  sideOf(playerId: string | null): Side | null { return (playerId && this.players.get(playerId)?.side) || null }
  player(playerId: string | null | undefined): Player | null { return (playerId && this.players.get(playerId)?.player) || null }

  /** Event coordinates count towards the goal the acting team attacks. The home side attacks right first, then left. */
  private place(point: Point, side: Side, period: number): Place {
    return this.attacksRight(side, period) ? { u: point.x, v: point.y } : { u: 100 - point.x, v: 100 - point.y }
  }
  private attacksRight = (side: Side, period: number) => (side === 'home') === (period === 1)

  private anchor(playerId: string | null | undefined, t: number, place: Place, hold = false) {
    if (!playerId) return
    const list = this.anchors.get(playerId) ?? []
    const last = list[list.length - 1]
    if (last && t < last.t) return
    if (last && t === last.t) list.pop()   // a later event in the same second wins
    list.push({ t, u: place.u, v: place.v, hold })
    this.anchors.set(playerId, list)
  }

  private stage({ event, t }: TimedEvent, index: number) {
    const { details } = event
    if (event.event_type === 'substitution') {
      const slot = this.slots.find(s => s.spells[s.spells.length - 1].player.player_id === details.player_out_id)
      const player = this.player(details.player_in_id)
      if (slot && player) slot.spells.push({ t, player })
      return
    }
    const side = this.sideOf(event.player_id)
    if (!side || !event.coordinates) return
    if (['kickoff', 'second_half_kickoff', 'pass', 'shot', 'possession_change'].includes(event.event_type)) this.owners.push({ t, side })

    const at = this.place(event.coordinates, side, event.period)
    const next = this.nextWithPlace(index)
    const gap = next ? next.t - t : 4
    const step: BallStep = { t, ...at, flight: 0, to: null, lift: 0 }
    const towardGoal = this.attacksRight(side, event.period) ? 100 : 0
    const staysWith = (playerId: string | null | undefined) => !!playerId && next?.event.player_id === playerId

    switch (event.event_type) {
      case 'pass': {
        this.anchor(event.player_id, t, at)
        if (details.end_coordinates) {
          step.to = this.place(details.end_coordinates, side, event.period)
          step.flight = Math.max(0.5, gap * 0.42)
          step.lift = Math.hypot(step.to.u - at.u, step.to.v - at.v) > 28 ? 9 : 0
          if (details.outcome === 'complete') this.anchor(details.recipient_id, t + step.flight, step.to, staysWith(details.recipient_id))
        }
        break
      }
      case 'shot': {
        this.anchor(event.player_id, t, at)
        step.flight = 1
        const wobble = hash(event.sequence_number)
        const behind = towardGoal === 100 ? 1 : -1
        if (details.outcome === 'goal') step.to = { u: towardGoal + behind * 1.6, v: 45.8 + wobble * 8.4 }
        else if (details.outcome === 'missed') {
          step.to = { u: towardGoal + behind * 3.4, v: wobble < 0.5 ? 41 - wobble * 14 : 52 + wobble * 14 }
          step.flight = 1.3
          step.lift = 7
        } else if (details.outcome === 'blocked') {
          step.to = { u: lerp(at.u, towardGoal, 0.3), v: lerp(at.v, 50, 0.3) }
          step.flight = Math.min(0.6, gap * 0.8)
          this.anchor(details.blocked_by_player_id, t + step.flight, step.to)
        } else if (next?.event.event_type === 'save') step.to = this.eventPlace(next.event)
        break
      }
      case 'goal': {
        step.u = towardGoal + (towardGoal ? 1.6 : -1.6)
        step.v = 45.8 + hash(event.sequence_number - 1) * 8.4   // where the shot before it ended
        this.celebrate(event, t, side, towardGoal, gap)
        break
      }
      case 'tackle':
      case 'foul': {
        const other = details.tackled_player_id ?? details.fouled_player_id
        const lost = details.outcome === 'lost'   // the player on the ball kept it
        this.anchor(event.player_id, t, { u: at.u + (lost ? 2.4 : 0), v: at.v + 1.5 })
        this.anchor(other, t, lost ? at : { u: at.u - 2.2, v: at.v - 1 }, staysWith(other))
        break
      }
      default:
        this.anchor(event.player_id, t, at, staysWith(event.player_id))
    }
    this.steps.push(step)
  }

  /** The scorer runs to the nearer corner and the closest team-mates follow. */
  private celebrate(event: MatchEvent, t: number, side: Side, goalU: number, gap: number) {
    if (gap < 25) return
    const corner = { u: goalU ? 95 : 5, v: (event.coordinates?.y ?? 50) > 50 === (goalU === 100) ? 91 : 9 }
    const scorer = event.player_id
    const mates = this.slots
      .filter(s => s.side === side && s.line !== 'GK')
      .map(s => s.spells[s.spells.length - 1].player.player_id)
      .filter(id => id !== scorer)
      .sort((a, b) => hash(event.sequence_number + a.length + a.charCodeAt(a.length - 1)) - hash(event.sequence_number + b.length + b.charCodeAt(b.length - 1)))
      .slice(0, 5)
    this.anchor(scorer, t + 5, corner, true)
    this.anchor(scorer, t + 18, corner)
    mates.forEach((id, i) => {
      const angle = (i / 5) * Math.PI * 2
      const spot = { u: corner.u + Math.cos(angle) * 4, v: corner.v + Math.sin(angle) * 6 }
      this.anchor(id, t + 7 + i * 0.6, spot, true)
      this.anchor(id, t + 18, spot)
    })
  }

  private nextWithPlace(index: number): TimedEvent | null {
    for (let i = index + 1; i < this.timeline.events.length; i++) {
      const { event } = this.timeline.events[i]
      if (event.event_type === 'halftime' || event.event_type === 'full_time') return this.timeline.events[i]
      if (event.coordinates) return this.timeline.events[i]
    }
    return null
  }
  private eventPlace(event: MatchEvent): Place | null {
    const side = this.sideOf(event.player_id)
    return side && event.coordinates ? this.place(event.coordinates, side, event.period) : null
  }

  ball(t: number): Ball {
    const index = lastAt(this.steps, t)
    if (index < 0) return { u: 50, v: 50, height: 0 }
    const step = this.steps[index]
    const since = t - step.t
    if (step.to && since < step.flight) {
      const k = since / step.flight
      return { u: lerp(step.u, step.to.u, k), v: lerp(step.v, step.to.v, k), height: Math.sin(k * Math.PI) * step.lift }
    }
    const from = step.to ?? step
    const next = this.steps[index + 1]
    const half = this.timeline.halfLength[0]
    if (!next || (step.t < half && next.t >= half)) return { ...pick(from), height: 0 }
    const start = step.t + step.flight
    const rest = next.t - start
    // Long gaps mean the ball is dead: it waits, then someone brings it to the restart.
    const k = rest > 10 ? smooth((t - (next.t - 5)) / 4) : clamp((t - start) / (rest || 1), 0, 1)
    return { u: lerp(from.u, next.u, k), v: lerp(from.v, next.v, k), height: 0 }
  }

  /** The ball's place averaged over a few seconds, so the team shape glides instead of jumping. */
  private play(t: number): Place {
    let u = 0
    let v = 0
    for (const offset of [-6, -3, 0, 3]) {
      const ball = this.ball(Math.max(0, t + offset))
      u += ball.u / 4
      v += ball.v / 4
    }
    return { u, v }
  }

  /** 1: home has the ball, -1: away. Averaged over the last seconds, so quick turnovers do not make the teams twitch. */
  private ownership(t: number): number {
    const WINDOW = 5
    let sum = 0
    let end = t
    for (let i = lastAt(this.owners, t); i >= 0 && end > t - WINDOW; i--) {
      const start = Math.max(this.owners[i].t, t - WINDOW)
      sum += (end - start) * (this.owners[i].side === 'home' ? 1 : -1)
      end = start
    }
    return sum / WINDOW
  }

  private formation(slot: Slot, number: number, t: number, period: number, play: Place, owned: number): Place {
    const right = this.attacksRight(slot.side, period)
    const ballX = right ? play.u : 100 - play.u      // 0: at our own goal, 100: at theirs
    const ballY = right ? play.v : 100 - play.v
    const attack = slot.side === 'home' ? owned : -owned
    let x: number
    let y: number
    if (slot.line === 'GK') {
      x = 4 + ballX * 0.07
      y = 50 + (ballY - 50) * 0.16
    } else {
      const k = ballX / 100
      const base = { DEF: lerp(13, 53, k), MID: lerp(28, 70, k), FWD: lerp(45, 84, k), GK: 0 }[slot.line]
      x = base + slot.depth + attack * 4
      const width = attack > 0 ? 1 : 0.86
      y = 50 + (slot.lane - 50) * lerp(0.86, width, Math.abs(attack)) + (ballY - 50) * 0.24
      // The nearer a defending player is, the more they step towards the ball.
      const distance = Math.hypot(ballX - x, (ballY - y) * 0.65)
      const press = Math.exp(-distance / 11) * 0.45 * clamp(-attack, 0, 1)
      x = lerp(x, ballX - 3, press)
      y = lerp(y, ballY, press)
      x += Math.sin(t * 0.21 + number * 2.4) * 1.3
      y += Math.sin(t * 0.17 + number * 4.1) * 1.8
      const lineup = this.lineup(t)
      x = lerp(x, Math.min(x * 0.66, 47), lineup)
    }
    x = clamp(x, 2, 96)
    y = clamp(y, 3, 97)
    return right ? { u: x, v: y } : { u: 100 - x, v: 100 - y }
  }

  /** 1 while everybody has to be in their own half for a kick-off, fading out afterwards. */
  private lineup(t: number): number {
    let value = 0
    for (const kickoff of this.kickoffs) {
      if (t > kickoff + 8) continue
      const goal = this.goals.filter(g => g.t < kickoff).pop()
      const from = goal && kickoff - goal.t < 200 ? Math.max(goal.t + 18, kickoff - 30) : kickoff - 30
      if (t >= from) value = Math.max(value, t <= kickoff ? smooth((t - from) / 12) : 1 - smooth((t - kickoff) / 8))
    }
    return t < 8 ? Math.max(value, 1 - smooth(t / 8)) : value
  }

  private position(slot: Slot, number: number, playerId: string, t: number, period: number, play: Place, owned: number): Place {
    const shape = this.formation(slot, number, t, period, play, owned)
    const list = this.anchors.get(playerId)
    if (!list) return shape
    const half = this.timeline.halfLength[0]
    const index = lastAt(list, t)
    let before: Anchor | undefined = list[index]
    let after: Anchor | undefined = list[index + 1]
    if (before && before.t < half && t >= half) before = undefined   // ends change over the break
    if (after && after.t >= half && t < half) after = undefined
    if (!before && !after) return shape
    const span = before && after ? after.t - before.t : 1
    const straight = before && after
      ? { u: lerp(before.u, after.u, (t - before.t) / span), v: lerp(before.v, after.v, (t - before.t) / span) }
      : (before ?? after)!
    if (before?.hold && after) return pick(straight)
    const away = Math.min(before ? t - before.t : Infinity, after ? after.t - t : Infinity)
    const pull = smooth(away / SETTLE)
    // Between two far-apart events the way there leads through the formation place.
    return { u: lerp(straight.u, shape.u, pull), v: lerp(straight.v, shape.v, pull) }
  }

  private where(slot: Slot, number: number, t: number): { player: Player; place: Place } {
    const spell = slot.spells[lastAt(slot.spells, t)] ?? slot.spells[0]
    const period = t < this.timeline.halfLength[0] ? 1 : 2
    let place = this.position(slot, number, spell.player.player_id, t, period, this.play(t), this.ownership(t))
    const since = t - spell.t
    if (spell.t > 0 && since < WALK && Math.abs(spell.t - this.timeline.halfLength[0]) > 1)
      place = { u: lerp(50, place.u, smooth(since / WALK)), v: lerp(-4, place.v, smooth(since / WALK)) }
    return { player: spell.player, place }
  }

  /** All players on the pitch, plus anyone still walking off. */
  actors(t: number): Actor[] {
    const result: Actor[] = this.slots.map((slot, number) => {
      const { player, place } = this.where(slot, number, t)
      const earlier = this.where(slot, number, Math.max(0, t - 0.5)).place
      const du = place.u - earlier.u
      const moved = Math.hypot(du, place.v - earlier.v)
      return { ...place, player, side: slot.side, moving: moved > 0.12, faceLeft: Math.abs(du) > 0.05 ? du < 0 : !this.attacksRight(slot.side, t < this.timeline.halfLength[0] ? 1 : 2) }
    })
    separate(result)
    this.slots.forEach((slot, number) => slot.spells.slice(1).forEach((spell, i) => {
      const since = t - spell.t
      if (since < 0 || since >= WALK || Math.abs(spell.t - this.timeline.halfLength[0]) <= 1) return
      const leaving = slot.spells[i].player
      const start = this.where({ ...slot, spells: [{ t: -1, player: leaving }] }, number, spell.t).place
      const k = smooth(since / WALK)
      result.push({ u: lerp(start.u, 47, k), v: lerp(start.v, -5, k), player: leaving, side: slot.side, moving: true, faceLeft: start.u > 47 })
    }))
    return result
  }

  /** The player the ball is with, or on its way to. */
  holder(t: number): Player | null {
    const index = lastAt(this.timeline.events, t)
    for (let i = index; i >= 0 && i > index - 4; i--) {
      const { event, t: at } = this.timeline.events[i]
      if (event.event_type === 'pass') {
        if (event.details.outcome !== 'complete') return t - at < 1.5 ? this.player(event.player_id) : null
        const arrived = this.steps[lastAt(this.steps, t)]
        return this.player(arrived && t - at < arrived.flight * 0.5 ? event.player_id : event.details.recipient_id)
      }
      if (event.event_type === 'tackle' && event.details.outcome === 'lost') return this.player(event.details.tackled_player_id)
      if (event.event_type === 'foul') return this.player(event.details.fouled_player_id)
      if (event.player_id && event.event_type !== 'yellow_card') return this.player(event.player_id)
    }
    return null
  }
}

const pick = ({ u, v }: Place): Place => ({ u, v })

/** Nudges players apart who would be drawn on top of each other. */
function separate(actors: Actor[]) {
  const before = actors.map(pick)
  for (let a = 0; a < actors.length; a++)
    for (let b = a + 1; b < actors.length; b++) {
      const du = before[b].u - before[a].u
      const dv = (before[b].v - before[a].v) * 0.8
      const distance = Math.hypot(du, dv)
      if (distance >= 3.4) continue
      const push = (3.4 - distance) / 2
      const [nu, nv] = distance < 0.01 ? [1, 0] : [du / distance, dv / distance]
      actors[a].u -= nu * push; actors[a].v -= nv * push
      actors[b].u += nu * push; actors[b].v += nv * push
    }
}
