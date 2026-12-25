// The match bundle, as written by backend/app/web/bundle.py.

export type Mode = 'broadcast' | 'analyst' | 'casual'
export type Side = 'home' | 'away'

export interface Team { team_id: string; name: string; short_name: string; stadium: string; city: string }
export interface Fixture { home: string; away: string; seed: number }
export interface TeamsReply { teams: Team[]; demo: Fixture }

export interface Player { player_id: string; display_name: string; shirt_number: number | null; position: 'GK' | 'DEF' | 'MID' | 'FWD' }
export interface TeamSheet { team_id: string; name: string; short_name: string; formation: string; starting_xi: Player[]; bench: Player[] }

export interface Lineup { formation: string; starting_xi: string[]; bench: string[] }
export interface Squad { players: Player[]; lineup: Lineup }
export interface Squads { formations: Record<string, Record<string, number>>; home: Squad; away: Squad }

export interface Point { x: number; y: number }
export interface MatchEvent {
  event_id: string
  sequence_number: number
  period: 1 | 2
  minute: number
  second: number
  team_id: string | null
  player_id: string | null
  coordinates: Point | null
  event_type:
    | 'kickoff' | 'second_half_kickoff' | 'halftime' | 'full_time' | 'pass' | 'possession_change' | 'tackle' | 'foul'
    | 'shot' | 'save' | 'goal' | 'yellow_card' | 'substitution'
  details: {
    outcome?: string
    recipient_id?: string | null
    end_coordinates?: Point | null
    tackled_player_id?: string
    fouled_player_id?: string
    blocked_by_player_id?: string | null
    assist_player_id?: string | null
    scoring_team_id?: string
    score_after?: { home: number; away: number }
    player_in_id?: string
    player_out_id?: string
    cause?: string
  }
}

export interface TeamNumbers {
  possession: number | null; shots: number; on_target: number; xg: number; big_chances: number; passes: number
  pass_percentage: number; tackles: number; fouls: number; saves: number; yellow_cards: number
}
export interface Frame {
  sequence: number; score: [number, number]; momentum: number; win: [number, number, number]; home: TeamNumbers; away: TeamNumbers
}

export interface Line {
  id: string; period: 1 | 2; start: number; end: number; minute: number; to_sequence: number
  kind: string; priority: number; emotion: string; text: string; source: 'azure' | 'fallback'
}

export interface Bundle {
  bundle_version: string
  metadata: { match_id: string; disclaimer: string; home_team: TeamSheet; away_team: TeamSheet; simulation: { seed: number } }
  period_length_seconds: Record<'1' | '2', number>
  events: MatchEvent[]
  analytics: Frame[]
  commentary: Record<Mode, Line[]>
  commentary_source: 'azure' | 'template'
}
