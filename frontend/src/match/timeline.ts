// Match time. `t` is seconds played since kick-off: the second half starts where first-half added time ended.

import type { Bundle, Frame, Line, MatchEvent } from '../types'

export interface TimedEvent { event: MatchEvent; t: number }
export interface TimedLine { line: Line; t: number }

export interface Timeline {
  events: TimedEvent[]
  halfLength: [number, number]
  total: number
  frames: Frame[]
}

export function buildTimeline(bundle: Bundle): Timeline {
  const halfLength: [number, number] = [bundle.period_length_seconds['1'], bundle.period_length_seconds['2']]
  const events = bundle.events.map(event => ({
    event,
    t: event.minute * 60 + event.second + (event.period === 2 ? halfLength[0] - 2700 : 0),
  }))
  return { events, halfLength, total: halfLength[0] + halfLength[1], frames: bundle.analytics }
}

export function timeLines(lines: Line[], timeline: Timeline): TimedLine[] {
  return lines.map(line => ({ line, t: line.start + (line.period === 2 ? timeline.halfLength[0] : 0) }))
}

/** Index of the last item at or before `t`, or -1. Items are in time order. */
export function lastAt(items: { t: number }[], t: number): number {
  let low = 0
  let high = items.length
  while (low < high) {
    const middle = (low + high) >> 1
    if (items[middle].t <= t) low = middle + 1
    else high = middle
  }
  return low - 1
}

export const periodAt = (timeline: Timeline, t: number): 1 | 2 => (t < timeline.halfLength[0] ? 1 : 2)

/** 12:34, or 45:00 +1 in added time. */
export function clockText(timeline: Timeline, t: number): { main: string; added: string } {
  const period = periodAt(timeline, t)
  const seconds = Math.floor(period === 1 ? t : t - timeline.halfLength[0] + 2700)
  const limit = period === 1 ? 2700 : 5400
  const shown = Math.min(seconds, limit)
  const pad = (n: number) => String(n).padStart(2, '0')
  return {
    main: `${pad(Math.floor(shown / 60))}:${pad(shown % 60)}`,
    added: seconds > limit ? `+${Math.floor((seconds - limit) / 60) + 1}` : '',
  }
}

/** The minute as football writes it: 0:30 is the 1st minute, first-half 46:10 is 45+2. */
export function minuteText(event: { period: number; minute: number }): string {
  const limit = event.period === 1 ? 45 : 90
  return event.minute >= limit ? `${limit}+${event.minute - limit + 1}'` : `${event.minute + 1}'`
}

export type Speed = 'auto' | number

/** Auto: quick through ordinary play, slow around chances and while substitutes come on, quick again through restarts. */
export function speedAt(timeline: Timeline, moments: number[], changes: number[], t: number, speed: Speed): number {
  if (speed !== 'auto') return speed
  const near = moments.some(moment => t > moment - 9 && t < moment + 10)
  if (near) return 2.5
  if (changes.some(change => t >= change && t < change + 14)) return 4
  const index = lastAt(timeline.events, t)
  const here = timeline.events[index]
  const next = timeline.events[index + 1]
  if (here && next && next.t - here.t > 14) return 24   // the ball is out of play
  return 9
}

export const chanceTimes = (timeline: Timeline) =>
  timeline.events.filter(({ event }) => event.event_type === 'shot').map(({ t }) => t)
/** When substitutes come on during play. Half-time changes happen out of sight. */
export const changeTimes = (timeline: Timeline) =>
  timeline.events.filter(({ event, t }) => event.event_type === 'substitution' && Math.abs(t - timeline.halfLength[0]) > 1).map(({ t }) => t)
