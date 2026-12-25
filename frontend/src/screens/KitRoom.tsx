import type { Choices } from '../match/choices'
import { sounds } from '../audio'
import { CLUBS } from '../data/clubs'
import { KITS } from '../data/kits'
import { clashes, type Kit } from '../pixel/kit'
import type { Fixture, Side, Team } from '../types'
import { Emblem, Model } from './Pixels'

interface Props {
  teams: Team[]; fixture: Fixture; demo: Fixture; setFixture: (f: Fixture) => void
  choices: Choices; setChoices: (c: Choices) => void; onBack: () => void; onDone: () => void
}

export function KitRoom({ teams, fixture, demo, setFixture, choices, setChoices, onBack, onDone }: Props) {
  const worn = (side: Side) => ({
    outfield: KITS[fixture[side]].outfield[choices[side].outfield],
    keeper: KITS[fixture[side]].keeper[choices[side].keeper],
  })
  const [home, away] = [worn('home'), worn('away')]
  const warnings = [
    clashes(home.outfield, away.outfield) && 'The two outfield kits look alike.',
    (clashes(home.keeper, home.outfield) || clashes(home.keeper, away.outfield)) && 'The home keeper looks like an outfield player.',
    (clashes(away.keeper, home.outfield) || clashes(away.keeper, away.outfield)) && 'The away keeper looks like an outfield player.',
  ].filter(Boolean)
  const featured = fixture.home === demo.home && fixture.away === demo.away && fixture.seed === demo.seed

  const row = (side: Side, part: 'outfield' | 'keeper', kits: Kit[]) => (
    <fieldset className="kit-row">
      <legend>{part === 'outfield' ? 'Players' : 'Goalkeeper'}</legend>
      {kits.map((kit, index) => (
        <button key={kit.id} className="kit" aria-pressed={choices[side][part] === index} title={kit.note}
          onClick={() => { sounds.move(); setChoices({ ...choices, [side]: { ...choices[side], [part]: index } }) }}>
          <Model kit={kit} keeper={part === 'keeper'} scale={2} still />
          <span>{kit.name}{kit.note ? '*' : ''}</span>
        </button>
      ))}
    </fieldset>
  )

  return (
    <main className="select">
      <header className="bar"><button className="button" onClick={onBack}>Back</button><h1>Kit room</h1><span className="bar-space" /></header>
      <div className="room">
        {(['home', 'away'] as const).map(side => {
          const team = teams.find(t => t.team_id === fixture[side])!
          const look = worn(side)
          return (
            <section key={side} className="locker" style={{ borderColor: CLUBS[team.team_id].main }} aria-label={`${team.name}, ${side}`}>
              <h2 style={{ background: CLUBS[team.team_id].main, color: CLUBS[team.team_id].text }}><Emblem team={team.team_id} size={32} />{team.name}</h2>
              <div className="mannequins">
                <Model kit={look.outfield} scale={4} />
                <Model kit={look.outfield} number={10} scale={4} />
                <Model kit={look.keeper} number={1} keeper scale={4} />
              </div>
              {row(side, 'outfield', KITS[team.team_id].outfield)}
              {row(side, 'keeper', KITS[team.team_id].keeper)}
            </section>
          )
        })}
      </div>
      <footer className="bar end">
        <div className="room-notes" aria-live="polite">
          {warnings.length ? <p className="warning">{warnings.join(' ')}</p> : <p>Kits are easy to tell apart.</p>}
          <p className="small">* Colour not confirmed by a published source.</p>
        </div>
        <label className="code">Match code
          <input type="number" min={1} max={2147483647} value={fixture.seed || ''} aria-describedby="code-help"
            onChange={e => setFixture({ ...fixture, seed: Math.min(2147483647, Math.max(0, Math.floor(Number(e.target.value)))) })} />
          <span id="code-help" className="small">{featured ? 'Featured match' : 'Same clubs, line-ups and code, same match'}</span>
        </label>
        <button className="button main" onClick={onDone} disabled={!fixture.seed}>Choose line-ups</button>
      </footer>
    </main>
  )
}
