import { useEffect, useState } from 'react'
import { loadMatch, loadTeams } from './api'
import { sounds, wake } from './audio'
import { defaultChoices, looksFor, randomSeed, type Choices } from './match/choices'
import { KitRoom } from './screens/KitRoom'
import { Match } from './screens/Match'
import { TeamSelect } from './screens/TeamSelect'
import { Title } from './screens/Title'
import { Tunnel } from './screens/Tunnel'
import type { Bundle, Fixture, TeamsReply } from './types'

type Screen = 'title' | 'teams' | 'kits' | 'tunnel' | 'match'

export function App() {
  const [reply, setReply] = useState<TeamsReply | null>(null)
  const [error, setError] = useState('')
  const [screen, setScreen] = useState<Screen>('title')
  const [fixture, setFixture] = useState<Fixture>({ home: 'ARS', away: 'LIV', seed: randomSeed() })
  const [choices, setChoices] = useState<Choices>(() => defaultChoices('ARS', 'LIV'))
  const [bundle, setBundle] = useState<Bundle | null>(null)

  const connect = () => { setError(''); loadTeams().then(setReply, (e: Error) => setError(e.message)) }
  useEffect(connect, [])

  const go = (next: Screen) => { wake(); sounds.select(); setScreen(next); scrollTo(0, 0) }
  const pickKits = (next: Fixture) => { setFixture(next); setChoices(defaultChoices(next.home, next.away)); go('kits') }
  const build = () => {
    setBundle(null)
    setError('')
    go('tunnel')
    loadMatch(fixture).then(setBundle, (e: Error) => setError(e.message))
  }

  if (!reply) return <Title error={error} retry={connect} />
  switch (screen) {
    case 'title': return <Title onStart={() => go('teams')} onDemo={() => pickKits(reply.demo)} />
    case 'teams': return <TeamSelect teams={reply.teams} fixture={fixture} onBack={() => go('title')} onDone={pickKits} />
    case 'kits': return <KitRoom teams={reply.teams} fixture={fixture} demo={reply.demo} setFixture={setFixture} choices={choices} setChoices={setChoices} onBack={() => go('teams')} onDone={build} />
    case 'tunnel': return <Tunnel teams={reply.teams} fixture={fixture} looks={looksFor(fixture, choices)} bundle={bundle} error={error} retry={build} onBack={() => go('kits')} onDone={() => go('match')} />
    case 'match': return bundle && <Match key={bundle.metadata.match_id} teams={reply.teams} bundle={bundle} looks={looksFor(fixture, choices)}
      onRematch={() => { setFixture({ ...fixture, seed: randomSeed() }); go('kits') }} onMenu={() => { setFixture({ ...fixture, seed: randomSeed() }); go('teams') }} />
  }
}
