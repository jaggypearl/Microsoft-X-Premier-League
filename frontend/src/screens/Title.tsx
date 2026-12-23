import { useEffect, useRef } from 'react'
import { CLUBS } from '../data/clubs'
import { KITS } from '../data/kits'
import { hash } from '../match/choreography'
import { playerSprite } from '../pixel/sprites'
import { reducedMotion } from './Pixels'

const W = 320
const H = 90

/** One player from every club, warming up. */
function WarmUp() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const ctx = ref.current!.getContext('2d')!
    const teams = Object.keys(KITS)
    let frame = 0
    const draw = (time: number) => {
      frame = requestAnimationFrame(draw)
      const clock = time / 1000
      for (let x = 0; x < W; x += 20) { ctx.fillStyle = (x / 20) % 2 ? '#378b3e' : '#3f9a46'; ctx.fillRect(x, 22, 20, H - 22) }
      ctx.fillStyle = '#343850'
      ctx.fillRect(0, 0, W, 22)
      for (let x = 0; x < W; x += 5) for (let row = 0; row < 3; row++) {
        const n = x + row * 71
        const up = Math.floor(clock * 3 + hash(n) * 4) % 4 === 0 ? 1 : 0
        ctx.fillStyle = CLUBS[teams[Math.floor(hash(n + 2) * 20)]].main
        ctx.fillRect(x, row * 6 + 5 - up, 4, 4)
        ctx.fillStyle = ['#f0c9a0', '#a86f46', '#d9a06c'][n % 3]
        ctx.fillRect(x + 1, row * 6 + 2 - up, 2, 3)
      }
      ctx.fillStyle = '#e9f0dc'
      ctx.fillRect(0, 26, W, 1)
      teams.map((team, i) => ({ team, i, y: 30 + (i % 4) * 11 })).sort((a, b) => a.y - b.y).forEach(({ team, i, y }) => {
        const x = Math.floor((i * 67 + clock * (22 + (i % 4) * 3)) % (W + 30)) - 20
        ctx.fillStyle = 'rgba(10,20,20,.3)'
        ctx.fillRect(x + 2, y + 21, 11, 3)
        ctx.drawImage(playerSprite(KITS[team].outfield[0], i + 1, (1 + (Math.floor(clock * 8 + i) % 2)) as 1 | 2, false, false), x, y)
      })
      if (reducedMotion()) cancelAnimationFrame(frame)
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [])
  return <canvas ref={ref} width={W} height={H} className="pixels warmup" aria-hidden="true" />
}

export function Title({ onStart, onDemo, error, retry }: { onStart?: () => void; onDemo?: () => void; error?: string; retry?: () => void }) {
  return (
    <main className="title">
      <h1><span>Inside</span> <span>the Game</span></h1>
      <WarmUp />
      {error ? (
        <div className="title-menu" role="alert"><p>{error}</p><button className="button main" onClick={retry}>Try again</button></div>
      ) : (
        <nav className="title-menu">
          <button className="button main" onClick={onStart} disabled={!onStart} autoFocus>New match</button>
          <button className="button" onClick={onDemo} disabled={!onDemo}>Featured: Hull v Brentford</button>
          <p>Every match is simulated. Real clubs, squads and 2026/27 kits; made-up results.</p>
        </nav>
      )}
    </main>
  )
}
