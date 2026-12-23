import { useEffect, useMemo, useRef, useState } from 'react'
import { lastAt, minuteText, type TimedLine } from '../match/timeline'
import type { Mode } from '../types'
import { Portrait, reducedMotion } from './Pixels'

const VOICES: { mode: Mode; name: string; about: string }[] = [
  { mode: 'broadcast', name: 'Broadcast', about: 'Live call' },
  { mode: 'analyst', name: 'Analyst', about: 'What the numbers say' },
  { mode: 'casual', name: 'Casual', about: 'Plain and simple' },
]

interface Props { mode: Mode; setMode: (m: Mode) => void; lines: TimedLine[]; now: number; ai: boolean; fast: boolean; playing: boolean }

export function Commentary({ mode, setMode, lines, now, ai, fast, playing }: Props) {
  // At high speed ordinary lines would flash past, so the box keeps to the important ones. The list below has them all.
  const spoken = useMemo(() => (fast ? lines.filter(({ line }) => line.priority <= 2) : lines), [lines, fast])
  const current = spoken[lastAt(spoken, now)]
  const text = current?.line.text ?? 'The teams are out. Waiting for the first whistle.'
  const id = current?.line.id ?? mode
  const [typed, setTyped] = useState(text.length)
  const typing = useRef('')

  useEffect(() => {
    if (typing.current === id) return
    typing.current = id
    if (reducedMotion()) return setTyped(text.length)
    setTyped(0)
    const timer = setInterval(() => setTyped(n => { if (n >= text.length) clearInterval(timer); return n + 3 }), 24)
    return () => clearInterval(timer)
  }, [id, text])

  const talking = playing && typed < text.length
  const earlier = lines.slice(Math.max(0, lastAt(lines, now) - 14), lastAt(lines, now) + 1).filter(({ line }) => line.id !== current?.line.id).reverse()
  const voice = VOICES.find(v => v.mode === mode)!
  return (
    <section className="commentary" aria-label="Commentary">
      <div className="voices" role="group" aria-label="Commentator">
        {VOICES.map(v => (
          <button key={v.mode} aria-pressed={mode === v.mode} onClick={() => setMode(v.mode)}>
            <Portrait mode={v.mode} talking={talking && v.mode === mode} size={48} /><span>{v.name}</span>
          </button>
        ))}
      </div>
      <div className={`speech mood-${current?.line.emotion ?? 'calm'}`}>
        <p className="speech-head"><b>{voice.about}</b><span>{current ? minuteText(current.line) : ''}</span></p>
        {/* The full text is there from the start for screen readers; only the look is typed out. */}
        <p className="speech-text" aria-hidden="true">{text.slice(0, typed)}<span className="untyped">{text.slice(typed)}</span></p>
        <p className="only-read" aria-live="polite">{text}</p>
      </div>
      <ol className="earlier" aria-label="Earlier lines" tabIndex={0}>
        {earlier.map(({ line }) => <li key={line.id}><b>{minuteText(line)}</b>{line.text}</li>)}
      </ol>
      <p className="small source">{ai ? 'Written by AI, checked against the match facts' : 'Built-in phrases, no AI used'}</p>
    </section>
  )
}
