import type { TeamLook } from '../pixel/scene'
import { CLUBS } from '../data/clubs'
import type { Bundle, Fixture, Side, Team } from '../types'
import { Emblem, Model } from './Pixels'

interface Props {
  teams: Team[]; fixture: Fixture; looks: Record<Side, TeamLook>; bundle: Bundle | null; error: string
  retry: () => void; onBack: () => void; onDone: () => void
}

export function Tunnel({ teams, fixture, looks, bundle, error, retry, onBack, onDone }: Props) {
  const stadium = teams.find(t => t.team_id === fixture.home)!.stadium
  return (
    <main className="select">
      <header className="bar"><button className="button" onClick={onBack}>Back</button><h1>{stadium}</h1><span className="bar-space" /></header>
      <div className="room">
        {(['home', 'away'] as const).map(side => {
          const team = teams.find(t => t.team_id === fixture[side])!
          const club = CLUBS[team.team_id]
          const sheet = bundle?.metadata[`${side}_team`]
          return (
            <section key={side} className="locker" style={{ borderColor: club.main }} aria-label={`${team.name} line-up`}>
              <h2 style={{ background: club.main, color: club.text }}><Emblem team={team.team_id} size={32} />{team.name}<small>{sheet?.formation}</small></h2>
              <div className="lineup">
                <div className="lineup-models"><Model kit={looks[side].kit} number={sheet?.starting_xi.at(-1)?.shirt_number ?? 9} scale={4} /></div>
                <ol>
                  {sheet
                    ? sheet.starting_xi.map(p => <li key={p.player_id}><b>{p.shirt_number ?? '-'}</b><span>{p.display_name}</span><i>{p.position}</i></li>)
                    : Array.from({ length: 11 }, (_, i) => <li key={i} className="waiting"><b>-</b><span>&nbsp;</span></li>)}
                </ol>
              </div>
            </section>
          )
        })}
      </div>
      <footer className="bar end">
        <div className="room-notes" aria-live="polite">
          {error ? <p className="warning" role="alert">{error}</p>
            : !bundle ? <p>Players are warming up...</p>
            : <p>{bundle.commentary_source === 'azure' ? 'Commentary for this match was written by AI and fact-checked.' : 'Commentary for this match uses built-in phrases, checked against the events.'}</p>}
        </div>
        {error ? <button className="button main" onClick={retry}>Try again</button> : <button className="button main" onClick={onDone} disabled={!bundle}>Kick off</button>}
      </footer>
    </main>
  )
}
