import { useEffect, useState } from 'react'
import { loadMatch, loadSquads, loadTeams } from './api'
import { sounds, wake } from './audio'
import { defaultChoices, looksFor, randomSeed, type Choices } from './match/choices'
import { KitRoom } from './screens/KitRoom'
import { LineUps } from './screens/LineUps'
import { Match } from './screens/Match'
import { TeamSelect } from './screens/TeamSelect'
import { Title } from './screens/Title'
import type { Bundle, Fixture, Lineup, Side, Squads, TeamsReply } from './types'

type Screen = 'title' | 'teams' | 'kits' | 'lineups' | 'match'

export function App() {
  const [reply, setReply] = useState<TeamsReply | null>(null)
  const [error, setError] = useState('')
  const [screen, setScreen] = useState<Screen>('title')
  const [fixture, setFixture] = useState<Fixture>({ home: 'ARS', away: 'LIV', seed: randomSeed() })
  const [choices, setChoices] = useState<Choices>(() => defaultChoices('ARS', 'LIV'))
  const [squads, setSquads] = useState<Squads | null>(null)
  const [lineups, setLineups] = useState<Record<Side, Lineup> | null>(null)
  const [building, setBuilding] = useState(false)
  const [bundle, setBundle] = useState<Bundle | null>(null)

  const connect = () => { setError(''); loadTeams().then(setReply, (e: Error) => setError(e.message)) }
  useEffect(connect, [])

  const go = (next: Screen) => { wake(); sounds.select(); setScreen(next); scrollTo(0, 0) }
  // Another fixture or match code brings its own suggested line-ups. A rematch keeps the ones you chose.
  const changeFixture = (next: Fixture) => { setFixture(next); setSquads(null); setLineups(null) }
  const pickKits = (next: Fixture) => { changeFixture(next); setChoices(defaultChoices(next.home, next.away)); go('kits') }
  const pickLineups = () => {
    setError('')
    go('lineups')
    if (!squads) loadSquads(fixture).then(reply => { setSquads(reply); setLineups({ home: reply.home.lineup, away: reply.away.lineup }) }, (e: Error) => setError(e.message))
  }
  const build = () => {
    setBuilding(true)
    setError('')
    loadMatch(fixture, lineups!)
      .then(next => { setBundle(next); go('match') }, (e: Error) => setError(e.message))
      .finally(() => setBuilding(false))
  }

  if (!reply) return <Title error={error} retry={connect} />
  switch (screen) {
    case 'title': return <Title onStart={() => go('teams')} onDemo={() => pickKits(reply.demo)} />
    case 'teams': return <TeamSelect teams={reply.teams} fixture={fixture} onBack={() => go('title')} onDone={pickKits} />
    case 'kits': return <KitRoom teams={reply.teams} fixture={fixture} demo={reply.demo} setFixture={changeFixture} choices={choices} setChoices={setChoices} onBack={() => go('teams')} onDone={pickLineups} />
    case 'lineups': return <LineUps teams={reply.teams} fixture={fixture} looks={looksFor(fixture, choices)} squads={squads} lineups={lineups} setLineups={setLineups}
      building={building} error={error} retry={pickLineups} onBack={() => go('kits')} onDone={build} />
    case 'match': return bundle && <Match key={bundle.metadata.match_id} teams={reply.teams} bundle={bundle} looks={looksFor(fixture, choices)}
      onRematch={() => { setFixture({ ...fixture, seed: randomSeed() }); go('lineups') }} onMenu={() => { changeFixture({ ...fixture, seed: randomSeed() }); go('teams') }} />
  }
}
