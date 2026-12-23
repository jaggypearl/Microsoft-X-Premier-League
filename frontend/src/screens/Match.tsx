import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { crowd, isMuted, setMuted, sounds, wake } from '../audio'
import { CLUBS } from '../data/clubs'
import { Choreography } from '../match/choreography'
import { buildTimeline, chanceTimes, clockText, lastAt, minuteText, periodAt, speedAt, timeLines, type Speed, type TimedEvent } from '../match/timeline'
import { HEIGHT, Scene, WIDTH, type TeamLook } from '../pixel/scene'
import type { Bundle, Mode, Side, Team } from '../types'
import { Commentary } from './Commentary'
import { Emblem, reducedMotion } from './Pixels'
import { Panel } from './Panel'

interface Props { teams: Team[]; bundle: Bundle; looks: Record<Side, TeamLook>; onRematch: () => void; onMenu: () => void }

const SPEEDS: { value: Speed; label: string; hint: string }[] = [
  { value: 'auto', label: 'Auto', hint: 'Quick through ordinary play, slow around chances' },
  { value: 1, label: '1x', hint: 'Real time' }, { value: 4, label: '4x', hint: '' }, { value: 15, label: '15x', hint: '' }, { value: 60, label: '60x', hint: '' },
]
const BREAK = 5   // real seconds the half-time board stays up

export function Match({ teams, bundle, looks, onRematch, onMenu }: Props) {
  const { home_team: home, away_team: away } = bundle.metadata
  const stadium = teams.find(t => t.team_id === home.team_id)!.stadium
  const timeline = useMemo(() => buildTimeline(bundle), [bundle])
  const choreography = useMemo(() => new Choreography(bundle, timeline), [bundle, timeline])
  const scene = useMemo(() => new Scene(choreography, home.team_id, away.team_id, stadium, looks), [choreography, home, away, stadium, looks])
  const chances = useMemo(() => chanceTimes(timeline), [timeline])
  const goals = useMemo(() => timeline.events.filter(({ event }) => event.event_type === 'goal'), [timeline])
  const cards = useMemo(() => timeline.events.filter(({ event }) => event.event_type === 'yellow_card'), [timeline])

  const canvas = useRef<HTMLCanvasElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const time = useRef(0)
  const rest = useRef(0)                 // real seconds left of the half-time break
  const [now, setNow] = useState(0)
  const [resting, setResting] = useState(false)
  const [playing, setPlaying] = useState(true)
  const [speed, setSpeed] = useState<Speed>('auto')
  const [mode, setMode] = useState<Mode>('broadcast')
  const [quiet, setQuiet] = useState(isMuted())
  const [scale, setScale] = useState(2)
  const lines = useMemo(() => timeLines(bundle.commentary[mode], timeline), [bundle, mode, timeline])
  const control = useRef({ playing, speed })
  control.current = { playing, speed }

  const seek = useCallback((t: number) => {
    time.current = Math.max(0, Math.min(timeline.total, t))
    rest.current = 0
    setResting(false)
    setNow(time.current)
  }, [timeline])

  // Whole or half multiples keep the pixels even.
  useEffect(() => {
    const fit = () => {
      const { width, height } = stage.current!.getBoundingClientRect()
      const room = Math.min(width / WIDTH, innerWidth > 1000 ? height / HEIGHT : Infinity) * devicePixelRatio
      setScale((room >= 1 ? Math.floor(room * 2) / 2 : room) / devicePixelRatio)
    }
    fit()
    const observer = new ResizeObserver(fit)
    observer.observe(stage.current!)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const ctx = canvas.current!.getContext('2d')!
    const still = reducedMotion()
    const half = timeline.halfLength[0]
    let frame = 0
    let last = performance.now()
    let shown = -1
    let heard = lastAt(timeline.events, time.current)
    const loop = (stamp: number) => {
      frame = requestAnimationFrame(loop)
      const passed = Math.min(0.1, (stamp - last) / 1000)
      last = stamp
      const { playing, speed } = control.current
      if (playing && rest.current > 0) {
        rest.current -= passed
        if (rest.current <= 0) { rest.current = 0; setResting(false) }
      } else if (playing && time.current < timeline.total) {
        const before = time.current
        let next = Math.min(timeline.total, before + passed * speedAt(timeline, chances, before, speed))
        if (before < half && next >= half) { next = half; rest.current = BREAK; setResting(true) }
        time.current = next
      }
      const t = time.current
      const index = lastAt(timeline.events, t)
      if (index !== heard) {
        if (index > heard && index - heard < 12) {
          const kinds = new Set(timeline.events.slice(heard + 1, index + 1).map(({ event }) => event.event_type))
          if (kinds.has('goal')) sounds.goal()
          else if (kinds.has('full_time')) sounds.fullTime()
          else if (kinds.has('halftime') || kinds.has('kickoff') || kinds.has('second_half_kickoff') || kinds.has('foul')) sounds.whistle()
          else if (kinds.has('yellow_card')) sounds.card()
          else if (kinds.has('shot')) sounds.shot()
          else if (kinds.has('pass') && speed !== 60) sounds.kick()
        }
        heard = index
      }
      const goal = goals[lastAt(goals, t)]
      const mood = goal && t - goal.t < 22 ? choreography.sideOf(goal.event.player_id) : null
      const card = cards[lastAt(cards, t)]
      scene.draw(ctx, { t, clock: stamp / 1000, mood, still, carded: card && t - card.t < 16 ? choreography.player(card.event.player_id) : null })
      const near = chances.some(c => t > c - 5 && t < c + 3)
      crowd(!playing ? 0.1 : mood ? 1 : near ? 0.6 : 0.28)
      if (Math.abs(stamp - shown) > 100) { shown = stamp; setNow(t) }
    }
    frame = requestAnimationFrame(loop)
    return () => { cancelAnimationFrame(frame); crowd(0) }
  }, [timeline, choreography, scene, chances, goals, cards])

  const finished = now >= timeline.total
  const toggle = useCallback(() => { wake(); if (time.current >= timeline.total) seek(0); setPlaying(p => (time.current === 0 ? true : !p)) }, [timeline, seek])
  const nextChance = useCallback(() => {
    const next = chances.find(c => c - 8 > time.current + 1)
    seek(next === undefined ? timeline.total : next - 8)
    setPlaying(true)
  }, [chances, seek, timeline])
  const mute = useCallback(() => { wake(); setMuted(!isMuted()); setQuiet(isMuted()) }, [])

  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if ((event.target as HTMLElement).closest('button, input, [role=tab]') && [' ', 'Enter', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return
      if (event.ctrlKey || event.metaKey || event.altKey) return
      if (event.key === ' ') { event.preventDefault(); toggle() }
      else if (event.key === 'ArrowRight') seek(time.current + 30)
      else if (event.key === 'ArrowLeft') seek(time.current - 30)
      else if (event.key === 'n') nextChance()
      else if (event.key === 'm') mute()
    }
    addEventListener('keydown', press)
    return () => removeEventListener('keydown', press)
  }, [toggle, seek, nextChance, mute])

  const index = lastAt(timeline.events, now)
  const applied = index < 0 ? 0 : timeline.events[index].event.sequence_number
  const frame = timeline.frames[lastFrame(timeline.frames, applied)]
  const clock = clockText(timeline, now)
  const goal = goals[lastAt(goals, now)]
  const showGoal = goal && now - goal.t < 11
  const goalSide = goal && choreography.sideOf(goal.event.player_id)
  const recent = timeline.events[index]
  const change = recent && recent.event.event_type === 'substitution' && now - recent.t < 20 ? timeline.events.filter(e => e.t === recent.t && e.event.event_type === 'substitution') : []
  const period = periodAt(timeline, now)

  return (
    <main className="match">
      <header className="score" aria-label={`${home.name} ${frame.score[0]}, ${away.name} ${frame.score[1]}`}>
        <TeamName side="home" id={home.team_id} name={home.name} short={home.short_name} />
        <output className="score-goals">{frame.score[0]}-{frame.score[1]}</output>
        <TeamName side="away" id={away.team_id} name={away.name} short={away.short_name} />
        <div className="score-clock"><b>{clock.main}</b><span>{clock.added || (finished ? 'Full time' : resting ? 'Half time' : period === 1 ? '1st half' : '2nd half')}</span></div>
      </header>

      <div className="stage" ref={stage}>
        <div className="screen" style={{ width: WIDTH * scale, height: HEIGHT * scale }}>
          <canvas ref={canvas} width={WIDTH} height={HEIGHT} className="pixels" role="img" aria-label={`Match at ${stadium}. Events are listed in the Events tab.`} />
          {showGoal && goalSide && (
            <div className="goal" style={{ background: CLUBS[goalSide === 'home' ? home.team_id : away.team_id].main, color: CLUBS[goalSide === 'home' ? home.team_id : away.team_id].text }}>
              <strong>Goal!</strong>
              <span>{choreography.player(goal.event.player_id)?.display_name} {minuteText(goal.event)}</span>
            </div>
          )}
          {change.length > 0 && !resting && !showGoal && (
            <ul className="change">
              {change.slice(0, 3).map(({ event }) => (
                <li key={event.event_id}><b className="in">In</b> {choreography.player(event.details.player_in_id)?.display_name} <b className="out">Out</b> {choreography.player(event.details.player_out_id)?.display_name}</li>
              ))}
            </ul>
          )}
          {(resting || finished) && (
            <div className="board" role="status">
              <h2>{finished ? 'Full time' : 'Half time'}</h2>
              <p className="board-score"><Emblem team={home.team_id} size={48} />{frame.score[0]}-{frame.score[1]}<Emblem team={away.team_id} size={48} /></p>
              <Scorers goals={goals.filter(g => g.t <= now)} choreography={choreography} />
              {finished && <div className="board-actions"><button className="button main" onClick={onRematch}>Rematch</button><button className="button" onClick={() => { seek(0); setPlaying(true) }}>Watch again</button><button className="button" onClick={onMenu}>New clubs</button></div>}
            </div>
          )}
          <span className="approximate">Off-ball positions are approximate</span>
        </div>
      </div>

      <aside className="side-column">
        <Commentary mode={mode} setMode={setMode} lines={lines} now={now} ai={bundle.commentary_source === 'azure'} fast={speed !== 'auto' && speed > 4} playing={playing} />
        <Panel bundle={bundle} timeline={timeline} choreography={choreography} frame={frame} now={now} />
      </aside>

      <footer className="controls">
        <button className="button main play" onClick={toggle}>{finished ? 'Replay' : playing ? 'Pause' : 'Play'}</button>
        <Scrubber now={now} timeline={timeline} goals={goals} cards={cards} choreography={choreography} colors={[CLUBS[home.team_id].main, CLUBS[away.team_id].main]} seek={seek} label={`${clock.main} ${clock.added}`} />
        <button className="button" onClick={nextChance} disabled={finished}>Next chance</button>
        <div className="speeds" role="group" aria-label="Speed">
          {SPEEDS.map(s => <button key={s.label} className="button" aria-pressed={speed === s.value} title={s.hint || undefined} onClick={() => { sounds.move(); setSpeed(s.value) }}>{s.label}</button>)}
        </div>
        <button className="button" onClick={mute} aria-pressed={!quiet}>{quiet ? 'Sound off' : 'Sound on'}</button>
        <button className="button" onClick={onMenu}>Quit</button>
      </footer>
    </main>
  )
}

function lastFrame(frames: { sequence: number }[], sequence: number): number {
  let i = Math.min(sequence, frames.length - 1)
  while (i > 0 && frames[i].sequence > sequence) i--
  return i
}

function TeamName({ side, id, name, short }: { side: Side; id: string; name: string; short: string }) {
  return (
    <div className={`score-team ${side}`} style={{ background: CLUBS[id].main, color: CLUBS[id].text }}>
      <span className="score-emblem"><Emblem team={id} size={32} /></span><span className="long">{name}</span><span className="short">{short}</span>
    </div>
  )
}

function Scorers({ goals, choreography }: { goals: TimedEvent[]; choreography: Choreography }) {
  if (!goals.length) return <p>No goals.</p>
  return (
    <ul className="scorers">
      {goals.map(({ event }) => <li key={event.event_id} className={choreography.sideOf(event.player_id) ?? ''}>{choreography.player(event.player_id)?.display_name} {minuteText(event)}</li>)}
    </ul>
  )
}

interface ScrubberProps {
  now: number; timeline: ReturnType<typeof buildTimeline>; goals: TimedEvent[]; cards: TimedEvent[]; choreography: Choreography
  colors: [string, string]; seek: (t: number) => void; label: string
}

/** Every match gets the same scale (55 minutes a half), so the bar does not reveal how much time will be added. */
function Scrubber({ now, timeline, goals, cards, choreography, colors, seek, label }: ScrubberProps) {
  const HALF = 55 * 60
  const first = timeline.halfLength[0]
  const toBar = (t: number) => (t < first ? t : t - first + HALF) / (2 * HALF)
  const fromBar = (x: number) => { const s = x * 2 * HALF; return s < HALF ? Math.min(s, first - 1) : s - HALF + first }
  return (
    <div className="scrubber">
      <input type="range" min={0} max={1} step={0.001} value={toBar(now)} aria-label="Match time" aria-valuetext={label} onChange={e => seek(fromBar(Number(e.target.value)))} />
      <i className="halfway" />
      {[...goals, ...cards].filter(({ t }) => t <= now).map(({ event, t }) => (
        <i key={event.event_id} className={event.event_type === 'goal' ? 'mark-goal' : 'mark-card'}
          style={{ left: `${toBar(t) * 100}%`, background: event.event_type === 'goal' ? colors[choreography.sideOf(event.player_id) === 'home' ? 0 : 1] : undefined }} />
      ))}
    </div>
  )
}
