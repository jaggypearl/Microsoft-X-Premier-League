import { readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
import { describe, expect, test } from 'vitest'
import { defaultChoices, looksFor } from '../src/match/choices'
import { CLUBS } from '../src/data/clubs'
import { EMBLEMS, INK } from '../src/data/emblems'
import { KITS } from '../src/data/kits'
import { Choreography } from '../src/match/choreography'
import { canSwap, swap, withFormation } from '../src/match/lineup'
import { buildTimeline, changeTimes, clockText, lastAt, minuteText, speedAt, timeLines } from '../src/match/timeline'
import { clashes } from '../src/pixel/kit'
import type { Bundle, Lineup, Player } from '../src/types'

const bundle = JSON.parse(gunzipSync(readFileSync(new URL('./match.json.gz', import.meta.url))).toString()) as Bundle
const timeline = buildTimeline(bundle)
const show = new Choreography(bundle, timeline)
const teams = Object.keys(CLUBS)
const half = timeline.halfLength[0]

describe('movement', () => {
  test('22 different players are on the pitch for the whole match, and they are the right ones', () => {
    const on = new Set([...bundle.metadata.home_team.starting_xi, ...bundle.metadata.away_team.starting_xi].map(p => p.player_id))
    let applied = 0
    for (let t = 0; t <= timeline.total; t += 20) {
      for (; applied < timeline.events.length && timeline.events[applied].t <= t; applied++) {
        const { event } = timeline.events[applied]
        if (event.event_type === 'substitution') { on.delete(event.details.player_out_id!); on.add(event.details.player_in_id!) }
      }
      const actors = show.actors(t).slice(0, 22)
      expect(new Set(actors.map(a => a.player.player_id))).toEqual(on)
      for (const a of actors) expect(a.u > -8 && a.u < 108 && a.v > -10 && a.v < 110, `${a.player.display_name} at ${t}`).toBe(true)
    }
  })

  test('the ball and the player are where each pass and shot happens', () => {
    for (const { event, t } of timeline.events) {
      if (event.event_type !== 'pass' && event.event_type !== 'shot') continue
      const right = (show.sideOf(event.player_id) === 'home') === (event.period === 1)
      const at = event.coordinates!
      const expected = right ? { u: at.x, v: at.y } : { u: 100 - at.x, v: 100 - at.y }
      const ball = show.ball(t)
      expect(Math.hypot(ball.u - expected.u, ball.v - expected.v), event.event_id).toBeLessThan(0.01)
      const player = show.actors(t).find(a => a.player.player_id === event.player_id)!
      expect(Math.hypot(player.u - expected.u, player.v - expected.v), event.event_id).toBeLessThan(7)   // players are nudged apart
    }
  })

  test('a goal ends in the goal the scorer attacks', () => {
    const goals = timeline.events.filter(({ event }) => event.event_type === 'goal')
    expect(goals.length).toBeGreaterThan(0)
    for (const { event, t } of goals) {
      const ball = show.ball(t)
      const right = (show.sideOf(event.player_id) === 'home') === (event.period === 1)
      expect(right ? ball.u > 100 : ball.u < 0).toBe(true)
      expect(ball.v > 44 && ball.v < 56).toBe(true)
    }
  })

  test('nobody jumps', () => {
    const jumps: string[] = []
    let before = show.actors(0)
    for (let t = 0.25; t < timeline.total; t += 0.25) {
      const now = show.actors(t)
      if (Math.abs(t - half) > 0.3)
        for (let i = 0; i < 22; i++) {
          if (now[i].player !== before[i].player) continue
          const moved = Math.hypot((now[i].u - before[i].u) * 1.05, (now[i].v - before[i].v) * 0.68)
          if (moved > 6) jumps.push(`${now[i].player.display_name} ${moved.toFixed(1)} m at ${t}`)
        }
      before = now
    }
    expect(jumps).toEqual([])
  })

  test('the same moment always looks the same', () => {
    const first = show.actors(1234.5)
    show.actors(4000)
    expect(show.actors(1234.5)).toEqual(first)
  })
})

describe('time', () => {
  test('added time', () => {
    expect(clockText(timeline, 30)).toEqual({ main: '00:30', added: '' })
    expect(clockText(timeline, half - 1).main).toBe('45:00')
    expect(clockText(timeline, half)).toEqual({ main: '45:00', added: '' })
    expect(minuteText({ period: 1, minute: 46 })).toBe("45+2'")
    expect(minuteText({ period: 2, minute: 46 })).toBe("47'")
  })

  test('no line appears before its event, and scores follow the goals', () => {
    for (const lines of Object.values(bundle.commentary))
      for (const { line, t } of timeLines(lines, timeline))
        expect(timeline.events.find(e => e.event.sequence_number === line.to_sequence)!.t).toBeLessThanOrEqual(t + 0.01)
    for (const { event } of timeline.events)
      if (event.event_type === 'goal') {
        expect(timeline.frames[event.sequence_number].score).toEqual([event.details.score_after!.home, event.details.score_after!.away])
        expect(timeline.frames[event.sequence_number - 1].score).not.toEqual(timeline.frames[event.sequence_number].score)
      }
    expect(timeline.events[lastAt(timeline.events, 0)].event.event_type).toBe('kickoff')
  })
})

describe('line-ups', () => {
  const sheet = bundle.metadata.home_team
  const spare = (n: number, position: Player['position']): Player => ({ player_id: `spare_${n}`, display_name: `Spare ${n}`, shirt_number: null, position })
  const players = [...sheet.starting_xi, ...sheet.bench, spare(1, 'GK'), spare(2, 'MID'), spare(3, 'MID'), spare(4, 'FWD'), spare(5, 'FWD')]
  const squad = new Map(players.map(p => [p.player_id, p]))
  const lineup: Lineup = { formation: sheet.formation, starting_xi: sheet.starting_xi.map(p => p.player_id), bench: sheet.bench.map(p => p.player_id) }
  const formations = { '4-3-3': { DEF: 4, MID: 3, FWD: 3 }, '4-2-3-1': { DEF: 4, MID: 5, FWD: 1 } }

  test('only swaps that leave a playable team are possible', () => {
    for (const a of squad.keys()) for (const b of squad.keys()) {
      if (!canSwap(lineup, squad, a, b)) continue
      const next = swap(lineup, a, b)
      expect(next.starting_xi.map(id => squad.get(id)!.position)).toEqual(sheet.starting_xi.map(p => p.position))
      expect(new Set([...next.starting_xi, ...next.bench]).size).toBe(11 + lineup.bench.length)
      expect(next).not.toEqual(lineup)
    }
    expect(canSwap(lineup, squad, lineup.starting_xi[0], 'spare_1')).toBe(true)
    expect(canSwap(lineup, squad, lineup.starting_xi[0], 'spare_2')).toBe(false)
    expect(canSwap(lineup, squad, 'spare_2', 'spare_3')).toBe(false)
  })

  test('changing the formation keeps a full, playable team', () => {
    for (const name of ['4-3-3', '4-2-3-1'] as const) {
      const next = withFormation(lineup, squad, formations, name)!
      const count = (position: string) => next.starting_xi.filter(id => squad.get(id)!.position === position).length
      expect({ GK: count('GK'), DEF: count('DEF'), MID: count('MID'), FWD: count('FWD') }).toEqual({ GK: 1, ...formations[name] })
      expect(new Set([...next.starting_xi, ...next.bench]).size).toBe(11 + lineup.bench.length)
    }
    const few = new Map(players.filter(p => p.position !== 'FWD' || p.player_id === 'spare_4').map(p => [p.player_id, p]))
    const start = { ...lineup, starting_xi: lineup.starting_xi.filter(id => few.has(id)), bench: lineup.bench.filter(id => few.has(id)) }
    expect(withFormation(start, few, formations, '4-3-3')).toBeNull()
  })
})

test('automatic speed leaves time to see a substitute come on', () => {
  const changes = changeTimes(timeline)
  expect(changes.length).toBeGreaterThan(0)
  for (const t of changes) expect(speedAt(timeline, [], changes, t + 1, 'auto')).toBe(4)
})

describe('clubs and kits', () => {
  const light = (hex: string) => {
    const [r, g, b] = [1, 3, 5].map(i => { const c = parseInt(hex.slice(i, i + 2), 16) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 })
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const contrast = (a: string, b: string) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05) }

  test('every club has a ground, an emblem and six kits', () => {
    expect(teams.length).toBe(20)
    for (const team of teams) {
      expect(KITS[team].outfield.length).toBe(3)
      expect(KITS[team].keeper.length).toBe(3)
      expect(EMBLEMS[team].map(row => row.length), team).toEqual(Array(16).fill(16))
      for (const ink of EMBLEMS[team].join('')) expect(ink === '.' || ink in INK, `${team} ${ink}`).toBe(true)
    }
  })

  test('shirt numbers can be read', () => {
    const weak = teams.flatMap(team => [...KITS[team].outfield, ...KITS[team].keeper]
      .filter(kit => contrast(kit.number, kit.plate ?? kit.body) < 2.6).map(kit => `${team} ${kit.name} ${contrast(kit.number, kit.plate ?? kit.body).toFixed(1)}`))
    expect(weak).toEqual([])
  })

  test('suggested kits never clash, for all 380 fixtures', () => {
    const bad: string[] = []
    for (const home of teams) for (const away of teams) {
      if (home === away) continue
      const { home: h, away: a } = looksFor({ home, away }, defaultChoices(home, away))
      const worn = [h.kit, a.kit, h.keeper, a.keeper]
      for (let i = 0; i < 4; i++) for (let j = i + 1; j < 4; j++) if (i !== 2 && clashes(worn[i], worn[j])) bad.push(`${home}-${away}: ${i}/${j}`)
    }
    expect(bad).toEqual([])
  })
})
