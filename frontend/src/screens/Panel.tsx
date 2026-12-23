import { useState } from 'react'
import { CLUBS } from '../data/clubs'
import type { Choreography } from '../match/choreography'
import { lastAt, minuteText, type Timeline } from '../match/timeline'
import type { Bundle, Frame, MatchEvent, TeamNumbers } from '../types'

type Tab = 'Stats' | 'Events' | 'Teams'
interface Props { bundle: Bundle; timeline: Timeline; choreography: Choreography; frame: Frame; now: number }

const ROWS: [string, (n: TeamNumbers) => number | null, string?][] = [
  ['Possession', n => n.possession, '%'], ['Shots', n => n.shots], ['On target', n => n.on_target], ['Expected goals', n => n.xg],
  ['Big chances', n => n.big_chances], ['Passes', n => n.passes], ['Pass accuracy', n => n.pass_percentage, '%'], ['Tackles', n => n.tackles],
  ['Saves', n => n.saves], ['Fouls', n => n.fouls], ['Yellow cards', n => n.yellow_cards],
]

export function Panel({ bundle, timeline, choreography, frame, now }: Props) {
  const [tab, setTab] = useState<Tab>('Stats')
  const { home_team: home, away_team: away } = bundle.metadata
  const colors = [CLUBS[home.team_id].main, CLUBS[away.team_id].main]
  return (
    <section className="panel" aria-label="Match information">
      <div className="tabs" role="group" aria-label="Show">
        {(['Stats', 'Events', 'Teams'] as const).map(name => <button key={name} aria-pressed={tab === name} onClick={() => setTab(name)}>{name}</button>)}
      </div>
      <div className="panel-body" tabIndex={0}>
        {tab === 'Stats' && <Stats frame={frame} colors={colors} names={[home.short_name, away.short_name]} />}
        {tab === 'Events' && <Events timeline={timeline} choreography={choreography} now={now} colors={colors} />}
        {tab === 'Teams' && <Teams bundle={bundle} choreography={choreography} now={now} colors={colors} />}
      </div>
    </section>
  )
}

/** Blocks instead of a smooth bar. */
function Blocks({ share, colors, label }: { share: number[]; colors: string[]; label: string }) {
  const COUNT = 25
  const total = share.reduce((a, b) => a + b, 0) || 1
  let edge = 0
  const edges = share.map(s => (edge += (s / total) * COUNT))
  return (
    <div className="blocks" role="img" aria-label={label}>
      {Array.from({ length: COUNT }, (_, i) => <i key={i} style={{ background: colors[Math.max(0, edges.findIndex(e => i + 0.5 < e))] }} />)}
    </div>
  )
}

function Stats({ frame, colors, names }: { frame: Frame; colors: string[]; names: string[] }) {
  const [win, draw, lose] = frame.win.map(p => Math.round(p * 100))
  const pressure = frame.momentum
  return (
    <>
      <h3>Chance to win <span>estimate</span></h3>
      <Blocks share={frame.win} colors={[colors[0], '#6d7590', colors[1]]} label={`${names[0]} ${win}%, draw ${draw}%, ${names[1]} ${lose}%`} />
      <p className="triple"><b>{win}%</b><span>Draw {draw}%</span><b>{lose}%</b></p>
      <h3>Pressure <span>last 5 minutes</span></h3>
      <Blocks share={[100 + pressure, 100 - pressure]} colors={colors} label={`Pressure ${Math.round(pressure)} on a scale from -100, ${names[1]}, to 100, ${names[0]}`} />
      <table>
        <thead><tr><th scope="col">{names[0]}</th><td /><th scope="col">{names[1]}</th></tr></thead>
        <tbody>
          {ROWS.map(([name, value, unit = '']) => {
            const [a, b] = [value(frame.home), value(frame.away)]
            return <tr key={name}><td className={(a ?? 0) > (b ?? 0) ? 'ahead' : ''}>{a ?? '-'}{a === null ? '' : unit}</td><th scope="row">{name}</th><td className={(b ?? 0) > (a ?? 0) ? 'ahead' : ''}>{b ?? '-'}{b === null ? '' : unit}</td></tr>
          })}
        </tbody>
      </table>
    </>
  )
}

const LISTED = ['goal', 'shot', 'yellow_card', 'substitution', 'halftime', 'full_time']

function Events({ timeline, choreography, now, colors }: { timeline: Timeline; choreography: Choreography; now: number; colors: string[] }) {
  const name = (id?: string | null) => choreography.player(id)?.display_name ?? ''
  const describe = ({ event_type: type, details, player_id }: MatchEvent): [string, string] => {
    if (type === 'goal') return ['Goal', `${name(player_id)}${details.assist_player_id ? `, assist ${name(details.assist_player_id)}` : ''}`]
    if (type === 'shot') return [details.outcome === 'saved' ? 'Saved' : details.outcome === 'blocked' ? 'Blocked' : 'Missed', name(player_id)]
    if (type === 'yellow_card') return ['Booked', name(player_id)]
    if (type === 'substitution') return ['Change', `${name(details.player_in_id)} for ${name(details.player_out_id)}`]
    return [type === 'halftime' ? 'Half time' : 'Full time', '']
  }
  const past = timeline.events.slice(0, lastAt(timeline.events, now) + 1)
    .filter(({ event }) => LISTED.includes(event.event_type) && !(event.event_type === 'shot' && event.details.outcome === 'goal')).reverse()
  if (!past.length) return <p>Nothing to report yet.</p>
  return (
    <ol className="events">
      {past.map(({ event }) => {
        const [what, who] = describe(event)
        const side = choreography.sideOf(event.player_id ?? event.details.player_in_id ?? null)
        return (
          <li key={event.event_id} className={event.event_type} style={{ borderColor: side ? colors[side === 'home' ? 0 : 1] : undefined }}>
            <b>{minuteText(event)}</b><strong>{what}</strong><span>{who}</span>
          </li>
        )
      })}
    </ol>
  )
}

function Teams({ bundle, choreography, now, colors }: { bundle: Bundle; choreography: Choreography; now: number; colors: string[] }) {
  return (
    <div className="teams">
      {(['home', 'away'] as const).map((side, i) => {
        const sheet = bundle.metadata[`${side}_team`]
        return (
          <div key={side}>
            <h3 style={{ borderColor: colors[i] }}>{sheet.short_name} <span>{sheet.formation}</span></h3>
            <ol>
              {choreography.slots.filter(s => s.side === side).map(slot => {
                const { player, t } = slot.spells[lastAt(slot.spells, now)] ?? slot.spells[0]
                return <li key={player.player_id}><b>{player.shirt_number ?? '-'}</b>{player.display_name}{t > 0 && <em>on</em>}</li>
              })}
            </ol>
          </div>
        )
      })}
    </div>
  )
}
