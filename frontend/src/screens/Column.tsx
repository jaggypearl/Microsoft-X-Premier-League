import type { Choreography } from '../match/choreography'
import { lastAt, minuteText, type TimedEvent, type Timeline } from '../match/timeline'
import { shortName } from '../pixel/scene'
import type { Bundle, Frame, Side, TeamNumbers } from '../types'

export const VIEWS = ['Stats', 'Line-ups', 'Events'] as const
export type ColumnView = (typeof VIEWS)[number]

interface Props { side: Side; color: string; view: ColumnView; bundle: Bundle; timeline: Timeline; choreography: Choreography; frame: Frame; now: number }

/** One team's information, on that team's side of the screen. */
export function Column({ side, color, view, bundle, timeline, choreography, frame, now }: Props) {
  const sheet = bundle.metadata[`${side}_team`]
  const past = timeline.events.slice(0, lastAt(timeline.events, now) + 1).filter(({ event }) => event.team_id === sheet.team_id)
  return (
    <section className={`column ${side}`} aria-label={`${sheet.name}: ${view}`} tabIndex={0} style={{ borderColor: color }}>
      {view === 'Stats' && <Stats side={side} frame={frame} />}
      {view === 'Line-ups' && <Players side={side} formation={sheet.formation} choreography={choreography} past={past} now={now} />}
      {view === 'Events' && <Events choreography={choreography} past={past} />}
    </section>
  )
}

const ROWS: [string, (n: TeamNumbers) => number | null, string?][] = [
  ['Possession', n => n.possession, '%'], ['Shots', n => n.shots], ['On target', n => n.on_target], ['Expected goals', n => n.xg],
  ['Pass accuracy', n => n.pass_percentage, '%'], ['Fouls', n => n.fouls],
]

function Stats({ side, frame }: { side: Side; frame: Frame }) {
  const pressure = Math.round(50 + (side === 'home' ? frame.momentum : -frame.momentum) / 2)
  const win = Math.round(frame.win[side === 'home' ? 0 : 2] * 100)
  const rows: [string, string][] = ROWS.map(([name, value, unit = '']) => {
    const number = value(frame[side])
    return [name, number === null ? '-' : `${number}${unit}`]
  })
  rows.push(['Recent pressure', `${pressure}%`], ['Win chance (estimate)', `${win}%`])
  return <dl>{rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
}

function Players({ side, formation, choreography, past, now }: { side: Side; formation: string; choreography: Choreography; past: TimedEvent[]; now: number }) {
  const booked = new Set(past.filter(({ event }) => event.event_type === 'yellow_card').map(({ event }) => event.player_id))
  const changes = past.filter(({ event }) => event.event_type === 'substitution')
  const cameOn = new Map(changes.map(({ event }) => [event.details.player_in_id, minuteText(event)]))
  const row = (player: { player_id: string; display_name: string; shirt_number: number | null }, note?: string) => (
    <li key={player.player_id}><b>{player.shirt_number ?? '-'}</b><span>{shortName(player.display_name)}</span>{booked.has(player.player_id) && <i className="card" title="Booked" />}{note && <em>{note}</em>}</li>
  )
  return (
    <>
      <h3>{formation}</h3>
      <ol>
        {choreography.slots.filter(s => s.side === side).map(slot => {
          const { player } = slot.spells[lastAt(slot.spells, now)] ?? slot.spells[0]
          const minute = cameOn.get(player.player_id)
          return row(player, minute && `on ${minute}`)
        })}
      </ol>
      {changes.length > 0 && <><h3>Taken off</h3><ol className="off">{changes.map(({ event }) => row(choreography.player(event.details.player_out_id)!, minuteText(event)))}</ol></>}
    </>
  )
}

function Events({ choreography, past }: { choreography: Choreography; past: TimedEvent[] }) {
  const name = (id?: string | null) => shortName(choreography.player(id)?.display_name ?? '')
  const shown = past.filter(({ event }) => ['goal', 'yellow_card', 'substitution'].includes(event.event_type)).reverse()
  if (!shown.length) return <p>No goals, cards or changes yet.</p>
  return (
    <ol className="moments">
      {shown.map(({ event }) => (
        <li key={event.event_id}>
          <b>{minuteText(event)}</b>
          {event.event_type === 'goal' && <><strong>Goal</strong><span>{name(event.player_id)}</span>{event.details.assist_player_id && <small>Assist {name(event.details.assist_player_id)}</small>}</>}
          {event.event_type === 'yellow_card' && <><strong><i className="card" /> Booked</strong><span>{name(event.player_id)}</span></>}
          {event.event_type === 'substitution' && <><strong>Change</strong><span className="in">{name(event.details.player_in_id)}</span><small>for {name(event.details.player_out_id)}</small></>}
        </li>
      ))}
    </ol>
  )
}
