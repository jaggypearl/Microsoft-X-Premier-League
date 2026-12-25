import { useMemo, useState } from 'react'
import { sounds } from '../audio'
import { CLUBS } from '../data/clubs'
import { lanesFor } from '../match/choreography'
import { canSwap, swap, withFormation } from '../match/lineup'
import { shortName, type TeamLook } from '../pixel/scene'
import type { Fixture, Lineup, Player, Side, Squads, Team } from '../types'
import { Emblem, Figure } from './Pixels'

interface Props {
  teams: Team[]; fixture: Fixture; looks: Record<Side, TeamLook>; squads: Squads | null
  lineups: Record<Side, Lineup> | null; setLineups: (l: Record<Side, Lineup>) => void
  building: boolean; error: string; retry: () => void; onBack: () => void; onDone: () => void
}

export function LineUps({ teams, fixture, looks, squads, lineups, setLineups, building, error, retry, onBack, onDone }: Props) {
  return (
    <main className="select">
      <header className="bar"><button className="button" onClick={onBack} disabled={building}>Back</button><h1>Line-ups</h1><span className="bar-space" /></header>
      <div className="room">
        {squads && lineups && (['home', 'away'] as const).map(side => (
          <TeamSheet key={side} team={teams.find(t => t.team_id === fixture[side])!} side={side} look={looks[side]} squads={squads}
            lineup={lineups[side]} setLineup={lineup => setLineups({ ...lineups, [side]: lineup })} busy={building} />
        ))}
      </div>
      <footer className="bar end">
        <div className="room-notes" aria-live="polite">
          {error ? <p className="warning" role="alert">{error}</p>
            : building ? <p>Players are warming up...</p>
            : <p>Choose a player, then the one to swap with. Substitutes come on from the bench during the match.</p>}
        </div>
        {error && !squads ? <button className="button main" onClick={retry}>Try again</button>
          : <button className="button main" onClick={onDone} disabled={!lineups || building}>Kick off</button>}
      </footer>
    </main>
  )
}

const HEIGHT = { GK: 3, DEF: 27, MID: 54, FWD: 78 }   // how far up the drawn pitch each line stands, in percent

interface SheetProps { team: Team; side: Side; look: TeamLook; squads: Squads; lineup: Lineup; setLineup: (l: Lineup) => void; busy: boolean }

function TeamSheet({ team, side, look, squads, lineup, setLineup, busy }: SheetProps) {
  const [chosen, setChosen] = useState<string | null>(null)
  const { players, lineup: suggested } = squads[side]
  const squad = useMemo(() => new Map(players.map(p => [p.player_id, p])), [players])
  const club = CLUBS[team.team_id]
  const get = (id: string) => squad.get(id)!

  const press = (id: string) => {
    sounds.move()
    if (chosen === null) return setChosen(id)
    if (canSwap(lineup, squad, chosen, id)) setLineup(swap(lineup, chosen, id))
    else if (chosen !== id) return setChosen(id)
    setChosen(null)
  }
  const shade = (id: string) => (chosen === null || chosen === id ? '' : canSwap(lineup, squad, chosen, id) ? 'possible' : 'faded')
  const common = (id: string) => ({ 'aria-pressed': chosen === id, onClick: () => press(id), disabled: busy, title: get(id).display_name })

  const lines = (['GK', 'DEF', 'MID', 'FWD'] as const).flatMap(line => {
    const group = lineup.starting_xi.map(get).filter(p => p.position === line)
    const lanes = lanesFor(lineup.formation, line, group.length)
    return group.map((player, i) => ({ player, left: lanes[i][1], bottom: HEIGHT[line] + lanes[i][0] }))
  })
  const order = (a: Player, b: Player) => 'GK DEF MID FWD'.indexOf(a.position) - 'GK DEF MID FWD'.indexOf(b.position) || (a.shirt_number ?? 100) - (b.shirt_number ?? 100)
  const list = (name: string, group: Player[]) => (
    <>
      <h3>{name}</h3>
      <ul>
        {group.sort(order).map(p => (
          <li key={p.player_id}><button className={shade(p.player_id)} {...common(p.player_id)}><b>{p.shirt_number ?? '-'}</b><span>{p.display_name}</span><i>{p.position}</i></button></li>
        ))}
      </ul>
    </>
  )

  return (
    <section className="locker" aria-label={`${team.name} line-up`}>
      <h2 style={{ background: club.main, color: club.text }}><Emblem team={team.team_id} size={32} />{team.name}</h2>
      <div className="sheet-tools">
        <div className="switch" role="group" aria-label="Formation">
          {Object.keys(squads.formations).map(name => {
            const next = name === lineup.formation ? lineup : withFormation(lineup, squad, squads.formations, name)
            return <button key={name} aria-pressed={name === lineup.formation} disabled={!next || busy} onClick={() => { sounds.move(); setChosen(null); if (next) setLineup(next) }}>{name}</button>
          })}
        </div>
        <button className="button" disabled={busy || lineup === suggested} onClick={() => { sounds.move(); setChosen(null); setLineup(suggested) }}>Reset</button>
      </div>
      <div className="sheet">
        <div className="sheet-pitch" style={{ background: club.grass[1] }}>
          <i className="sheet-circle" /><i className="sheet-box" />
          {lines.map(({ player, left, bottom }) => (
            <button key={player.player_id} className={`starter ${shade(player.player_id)}`} style={{ left: `${left}%`, bottom: `${bottom}%` }}
              aria-label={`${player.display_name}, ${player.position}, starting`} {...common(player.player_id)}>
              <Figure kit={player.position === 'GK' ? look.keeper : look.kit} number={player.shirt_number} keeper={player.position === 'GK'} scale={2} />
              <span>{shortName(player.display_name)}</span>
            </button>
          ))}
        </div>
        <div className="sheet-lists" tabIndex={0} aria-label="Bench and reserves">
          {list('Bench', lineup.bench.map(get))}
          {list('Not in the squad', players.filter(p => !lineup.starting_xi.includes(p.player_id) && !lineup.bench.includes(p.player_id)))}
        </div>
      </div>
    </section>
  )
}
