import { useRef, useState, type KeyboardEvent } from 'react'
import { randomSeed } from '../match/choices'
import { sounds } from '../audio'
import { CLUBS } from '../data/clubs'
import { KITS } from '../data/kits'
import type { Fixture, Side, Team } from '../types'
import { Emblem, Model } from './Pixels'

export function TeamSelect({ teams, fixture, onBack, onDone }: { teams: Team[]; fixture: Fixture; onBack: () => void; onDone: (f: Fixture) => void }) {
  const [pick, setPick] = useState({ home: fixture.home, away: fixture.away })
  const [turn, setTurn] = useState<Side>('home')
  const grid = useRef<HTMLDivElement>(null)

  const choose = (id: string) => {
    sounds.move()
    const other: Side = turn === 'home' ? 'away' : 'home'
    // Taking the other side's club swaps the two.
    setPick(pick[other] === id ? { ...pick, [turn]: id, [other]: pick[turn] } : { ...pick, [turn]: id })
    setTurn(other)
  }
  const shuffle = () => {
    const home = teams[Math.floor(Math.random() * teams.length)].team_id
    const rest = teams.filter(t => t.team_id !== home)
    setPick({ home, away: rest[Math.floor(Math.random() * rest.length)].team_id })
    sounds.move()
  }
  const arrows = (event: KeyboardEvent) => {
    const tiles = [...grid.current!.querySelectorAll('button')]
    const columns = getComputedStyle(grid.current!).gridTemplateColumns.split(' ').length
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columns, ArrowDown: columns }[event.key]
    if (!step) return
    event.preventDefault()
    tiles[tiles.indexOf(document.activeElement as HTMLButtonElement) + step]?.focus()
  }

  return (
    <main className="select">
      <header className="bar"><button className="button" onClick={onBack}>Back</button><h1>Pick two clubs</h1><button className="button" onClick={shuffle}>Random</button></header>
      <div className="select-body">
        {(['home', 'away'] as const).map(side => {
          const team = teams.find(t => t.team_id === pick[side])!
          const club = CLUBS[team.team_id]
          return (
            <button key={side} className={`side side-${side}`} aria-pressed={turn === side} onClick={() => setTurn(side)} style={{ background: club.main, color: club.text }}>
              <span className="side-role">{side === 'home' ? 'Home' : 'Away'}{turn === side ? ': choosing' : ''}</span>
              <Model kit={KITS[team.team_id].outfield[0]} scale={4} />
              <span className="side-name">{team.name}</span>
              <span className="side-ground">{side === 'home' ? `At ${team.stadium}` : team.city}</span>
            </button>
          )
        })}
        <div className="clubs" ref={grid} onKeyDown={arrows} role="group" aria-label="Clubs">
          {teams.map(team => {
            const side = pick.home === team.team_id ? 'home' : pick.away === team.team_id ? 'away' : undefined
            return (
              <button key={team.team_id} className="club" data-side={side} onClick={() => choose(team.team_id)}
                aria-label={`${team.name}${side ? `, chosen as ${side}` : ''}`} style={{ borderColor: CLUBS[team.team_id].main }}>
                <Emblem team={team.team_id} size={64} />
                <span>{team.short_name}</span>
                {side && <b>{side === 'home' ? 'H' : 'A'}</b>}
              </button>
            )
          })}
        </div>
      </div>
      <footer className="bar end"><button className="button main" onClick={() => onDone({ ...pick, seed: randomSeed() })}>Choose kits</button></footer>
    </main>
  )
}
