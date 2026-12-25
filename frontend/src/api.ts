import type { Bundle, Fixture, Lineup, Side, Squads, TeamsReply } from './types'

async function get<T>(path: string): Promise<T> {
  let reply: Response
  try {
    reply = await fetch(path)
  } catch {
    throw new Error('No answer from the match server. Start it with: python -m app.web')
  }
  const body = await reply.json().catch(() => null)
  if (!reply.ok || !body) throw new Error(body?.error ?? 'No answer from the match server. Start it with: python -m app.web')
  return body as T
}

export const loadTeams = () => get<TeamsReply>('/api/teams')
const address = (name: string, { home, away, seed }: Fixture) => `/api/${name}?home=${home}&away=${away}&seed=${seed}`
const written = ({ formation, starting_xi, bench }: Lineup) => encodeURIComponent([formation, starting_xi, bench].join(';'))

export const loadSquads = (fixture: Fixture) => get<Squads>(address('squads', fixture))
export const loadMatch = (fixture: Fixture, lineups: Record<Side, Lineup>) =>
  get<Bundle>(`${address('match', fixture)}&home_lineup=${written(lineups.home)}&away_lineup=${written(lineups.away)}`)
