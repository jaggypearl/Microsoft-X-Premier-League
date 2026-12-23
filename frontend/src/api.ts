import type { Bundle, Fixture, TeamsReply } from './types'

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
export const loadMatch = ({ home, away, seed }: Fixture) => get<Bundle>(`/api/match?home=${home}&away=${away}&seed=${seed}`)
