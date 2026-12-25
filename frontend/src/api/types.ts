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
