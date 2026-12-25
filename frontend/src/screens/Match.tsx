import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { crowd, isMuted, setMuted, sounds, wake } from '../audio'
import { CLUBS } from '../data/clubs'
import { kitColor } from '../pixel/color'
import { Choreography } from '../match/choreography'
import { buildTimeline, chanceTimes, changeTimes, clockText, lastAt, minuteText, speedAt, timeLines, type Speed, type TimedEvent } from '../match/timeline'
import { PITCH, Scene, sizeOf, type TeamLook } from '../pixel/scene'
import type { Bundle, MatchEvent, Mode, Side, Team } from '../types'
import { Commentary } from './Commentary'
import { Column, VIEWS, type ColumnView } from './Column'
import { Emblem, reducedMotion } from './Pixels'

interface Props { teams: Team[]; bundle: Bundle; looks: Record<Side, TeamLook>; onRematch: () => void; onMenu: () => void }

const SPEEDS: Speed[] = ['auto', 1, 4, 15, 60]
const BREAK = 5   // real seconds the half-time board stays up
const NOTICE = 4500   // real milliseconds a substitution stays on screen, whatever the speed

export function Match({ teams, bundle, looks, onRematch, onMenu }: Props) {
  const { home_team: home, away_team: away } = bundle.metadata
  const stadium = teams.find(t => t.team_id === home.team_id)!.stadium
  const timeline = useMemo(() => buildTimeline(bundle), [bundle])
  const choreography = useMemo(() => new Choreography(bundle, timeline), [bundle, timeline])
  const scene = useMemo(() => new Scene(choreography, home.team_id, stadium, looks), [choreography, home, stadium, looks])
  const chances = useMemo(() => chanceTimes(timeline), [timeline])
  const changes = useMemo(() => changeTimes(timeline), [timeline])
  const goals = useMemo(() => timeline.events.filter(({ event }) => event.event_type === 'goal'), [timeline])
  const cards = useMemo(() => timeline.events.filter(({ event }) => event.event_type === 'yellow_card'), [timeline])

  const canvas = useRef<HTMLCanvasElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const bottom = useRef<HTMLElement>(null)
  const time = useRef(0)
  const rest = useRef(0)                 // real seconds left of the half-time break
  const [now, setNow] = useState(0)
  const [resting, setResting] = useState(false)
  const [playing, setPlaying] = useState(true)
  const [speed, setSpeed] = useState<Speed>('auto')
  const [mode, setMode] = useState<Mode>('broadcast')
  const [quiet, setQuiet] = useState(isMuted())
  const [view, setView] = useState<ColumnView | null>('Stats')
  const [notice, setNotice] = useState<{ events: MatchEvent[]; until: number } | null>(null)
  const lines = useMemo(() => timeLines(bundle.commentary[mode], timeline), [bundle, mode, timeline])
  const control = useRef({ playing, speed })
  control.current = { playing, speed }

  const seek = useCallback((t: number) => {
    time.current = Math.max(0, Math.min(timeline.total, t))
    rest.current = 0
    setResting(false)
    setNotice(null)
    setNow(time.current)
  }, [timeline])

  // The ground fills the window. The pitch is as large as fits between the scoreboard, the side columns and the commentary.
  useLayoutEffect(() => {
    const fit = () => {
      const { width, height } = stage.current!.getBoundingClientRect()
      const wide = innerWidth > 900
      const room = wide ? { side: 176, top: 62, bottom: bottom.current!.offsetHeight + 36 } : { side: width * 0.05, top: height * 0.11, bottom: height * 0.08 }
      const free = height - room.top - room.bottom
      const scale = Math.max(0.5, Math.min((width - 2 * room.side) / PITCH.w, free / PITCH.h))   // window pixels per scene pixel
      const left = Math.ceil((width / scale - PITCH.w) / 2)
      const top = Math.ceil((room.top + (free - PITCH.h * scale) / 2) / scale)
      const frame = { left, right: left, top, bottom: Math.ceil(height / scale) - PITCH.h - top }
      scene.resize(frame)
      const size = sizeOf(frame)
      const c = canvas.current!
      Object.assign(c, size)
      c.style.width = `${size.width * scale}px`
      c.style.height = `${size.height * scale}px`
    }
    fit()
    const observer = new ResizeObserver(fit)
    observer.observe(stage.current!)
    observer.observe(bottom.current!)
    return () => observer.disconnect()
  }, [scene])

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
        let next = Math.min(timeline.total, before + passed * speedAt(timeline, chances, changes, before, speed))
        if (before < half && next >= half) { next = half; rest.current = BREAK; setResting(true) }
        time.current = next
      }
      const t = time.current
      const index = lastAt(timeline.events, t)
      setNotice(shown => (shown && stamp > shown.until ? null : shown))
      if (index !== heard) {
        if (index > heard && index - heard < 12) {
          const news = timeline.events.slice(heard + 1, index + 1).map(({ event }) => event)
          const kinds = new Set(news.map(event => event.event_type))
          if (kinds.has('substitution')) setNotice({ events: news.filter(event => event.event_type === 'substitution'), until: stamp + NOTICE })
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
  }, [timeline, choreography, scene, chances, changes, goals, cards])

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
      const target = event.target as HTMLElement
      if (target.closest('select') || (target.closest('button, input') && [' ', 'Enter', 'ArrowLeft', 'ArrowRight'].includes(event.key))) return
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
  const colors = { home: kitColor(looks.home.kit), away: kitColor(looks.away.kit) }
  const goalClub = goalSide && CLUBS[goalSide === 'home' ? home.team_id : away.team_id]

  return (
    <main className="match">
      <div className="stage" ref={stage}>
        <canvas ref={canvas} className="pixels" role="img" aria-label={`Match at ${stadium}. Goals, cards and changes are listed under Events.`} />
        {showGoal && goalClub && (
          <div className="goal" style={{ background: goalClub.main, color: goalClub.text }}>
            <strong>Goal</strong><span>{choreography.player(goal.event.player_id)?.display_name} {minuteText(goal.event)}</span>
          </div>
        )}
        {(resting || finished) && (
          <div className="board" role="status">
            <h2>{finished ? 'Full time' : 'Half time'}</h2>
            <p className="board-score"><Emblem team={home.team_id} size={48} />{frame.score[0]}-{frame.score[1]}<Emblem team={away.team_id} size={48} /></p>
            <Scorers goals={goals.filter(g => g.t <= now)} choreography={choreography} />
            {finished && <div className="board-actions"><button className="button main" onClick={onRematch}>Rematch</button><button className="button" onClick={() => { seek(0); setPlaying(true) }}>Watch again</button><button className="button" onClick={onMenu}>New clubs</button></div>}
          </div>
        )}
      </div>

      <header className="scorebug" aria-label={`${home.name} ${frame.score[0]}, ${away.name} ${frame.score[1]}, ${clock.main}`}>
        <ScoreTeam id={home.team_id} name={home.name} color={colors.home} />
        <output>{frame.score[0]}<i />{frame.score[1]}</output>
        <ScoreTeam id={away.team_id} name={away.name} color={colors.away} />
        <time>{resting ? 'HT' : finished ? 'FT' : clock.main}</time>
        {clock.added && !resting && !finished && <span className="added">{clock.added}</span>}
      </header>

      {view && (['home', 'away'] as const).map(side => <Column key={side} side={side} color={colors[side]} view={view} bundle={bundle} timeline={timeline} choreography={choreography} frame={frame} now={now} />)}

      <footer className="bottom" ref={bottom}>
        {notice && !resting && !finished && (['home', 'away'] as const).map(side => {
          const events = notice.events.filter(event => choreography.sideOf(event.details.player_in_id ?? null) === side)
          return events.length > 0 && (
            <div key={side} className={`change ${side}`} role="status" style={{ borderColor: colors[side] }}>
              <h2>Substitution</h2>
              {events.map(({ event_id, details }) => (
                <p key={event_id}><span className="in">On {choreography.player(details.player_in_id)?.display_name}</span><span className="out">Off {choreography.player(details.player_out_id)?.display_name}</span></p>
              ))}
            </div>
          )
        })}
        <Commentary mode={mode} setMode={setMode} lines={lines} now={now} ai={bundle.commentary_source === 'azure'} fast={speed !== 'auto' && speed > 4} playing={playing} />
        <div className="controls">
          <button className="button main play" onClick={toggle}>{finished ? 'Replay' : playing ? 'Pause' : 'Play'}</button>
          <Scrubber now={now} timeline={timeline} goals={goals} cards={cards} choreography={choreography} colors={[colors.home, colors.away]} seek={seek} label={`${clock.main} ${clock.added}`} />
          <button className="button" onClick={nextChance} disabled={finished}>Next chance</button>
          <label className="speed">Speed
            <select value={speed} onChange={e => { setSpeed(e.target.value === 'auto' ? 'auto' : Number(e.target.value)); e.target.blur() }}>
              {SPEEDS.map(s => <option key={s} value={s}>{s === 'auto' ? 'Auto' : `${s}x`}</option>)}
            </select>
          </label>
          <div className="switch" role="group" aria-label="Team information">
            {VIEWS.map(name => <button key={name} aria-pressed={view === name} title={view === name ? 'Press again to hide' : undefined} onClick={() => setView(view === name ? null : name)}>{name}</button>)}
          </div>
          <button className="button" onClick={mute}>{quiet ? 'Sound off' : 'Sound on'}</button>
          <button className="button" onClick={onMenu}>Quit</button>
        </div>
        <span className="approximate">Off-ball positions are approximate</span>
      </footer>
    </main>
  )
}

function lastFrame(frames: { sequence: number }[], sequence: number): number {
  let i = Math.min(sequence, frames.length - 1)
  while (i > 0 && frames[i].sequence > sequence) i--
  return i
}

function ScoreTeam({ id, name, color }: { id: string; name: string; color: string }) {
  return <div className="score-team" title={name} style={{ borderColor: color }}><Emblem team={id} size={32} /><b>{id}</b></div>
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
