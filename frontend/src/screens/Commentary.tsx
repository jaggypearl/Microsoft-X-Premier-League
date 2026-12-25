import { useEffect, useMemo, useRef, useState } from 'react'
import { lastAt, minuteText, type TimedLine } from '../match/timeline'
import type { Mode } from '../types'
import { Portrait, reducedMotion } from './Pixels'

const VOICES: { mode: Mode; name: string }[] = [
  { mode: 'broadcast', name: 'Broadcast' }, { mode: 'analyst', name: 'Analyst' }, { mode: 'casual', name: 'Casual' },
]

interface Props { mode: Mode; setMode: (m: Mode) => void; lines: TimedLine[]; now: number; ai: boolean; fast: boolean; playing: boolean }

export function Commentary({ mode, setMode, lines, now, ai, fast, playing }: Props) {
  // At high speed ordinary lines would flash past, so the box keeps to the important ones.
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
  return (
    <section className="commentary" aria-label="Commentary">
      <Portrait mode={mode} talking={talking} size={64} />
      <div className="speech">
        {/* The full text is there from the start for screen readers; only the look is typed out. */}
        <p aria-hidden="true">{current && <b>{minuteText(current.line)}</b>}{text.slice(0, typed)}<span className="untyped">{text.slice(typed)}</span></p>
        <p className="only-read" aria-live="polite">{text}</p>
      </div>
      <div className="voices">
        <div className="switch" role="group" aria-label="Commentator">
          {VOICES.map(v => <button key={v.mode} aria-pressed={mode === v.mode} onClick={() => setMode(v.mode)}>{v.name}</button>)}
        </div>
        {ai && <p className="small">Written by AI, fact-checked</p>}
      </div>
    </section>
  )
}
