export type Role = 'coach' | 'analyst' | 'player'

export interface Season {
  season_id: string
  label: string
}

export interface Membership {
  membership_id: string
  team_id: string
  team_name: string
  role: Role
  linked_player_id: string | null
  seasons: Season[]
}

export interface User {
  user_id: string
  name: string
  email: string
  is_admin: boolean
  memberships: Membership[]
}

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
}

export interface RegisterRequest {
  name: string
  email: string
  password: string
  invitation_token?: string
}

export interface Invitation {
  email: string
  team_name: string
  role: Role
}

export interface CreateTeamRequest {
  name: string
  season_label: string
}

/** Error body of every failed request. `field` is set when one input is wrong. */
export interface ApiErrorBody {
  code: string
  message: string
  field?: string
}

/** `sample` is only used by the mock API. */
export type MatchSource = 'statsbomb' | 'metrica' | 'idsse' | 'upload' | 'sample'

export type Side = 'home' | 'away'

export interface MatchSummary {
  match_id: string
  match_date: string
  home_team: string
  away_team: string
  home_score: number
  away_score: number
  source: MatchSource
  has_tracking: boolean
}

export interface MatchPlayer {
  player_id: string
  name: string
  side: Side
  position: string
}

export interface MatchDetail extends MatchSummary {
  season_label: string
  /** 1 and 2 are the halves, 3 and 4 the halves of extra time. */
  periods: number[]
  /** In line-up order, home team first. */
  players: MatchPlayer[]
}

export interface Shot {
  event_id: string
  side: Side
  player_id: string
  player_name: string
  period: number
  minute: number
  /** Metres on a 105 x 68 pitch; the team of the shot attacks towards x = 105 and y = 0 is on its left. */
  x: number
  y: number
  body_part: 'right_foot' | 'left_foot' | 'head' | 'other'
  situation: 'open_play' | 'corner' | 'free_kick' | 'penalty' | 'other'
  outcome: 'goal' | 'saved' | 'blocked' | 'post' | 'off_target'
  /** Null until the xG model has run. */
  xg: number | null
}

/** Number of actions in each cell of a grid over the pitch: `counts[row][column]`, same axes as `Shot`. */
export interface HeatmapData {
  events: number
  counts: number[][]
}

/** One team, or one of its players. */
export interface HeatmapFilter {
  side: Side
  player_id?: string
  period?: number
}
