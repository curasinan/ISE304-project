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

export interface TeamMember {
  membership_id: string
  user_id: string
  name: string
  email: string
  role: Role
  linked_player_id: string | null
}

export interface TeamInvitation {
  invitation_id: string
  email: string
  role: Role
  status: 'pending' | 'expired'
  expires_at: string
}

export interface TeamMembers {
  members: TeamMember[]
  /** Empty for everybody but the coach. */
  invitations: TeamInvitation[]
}

/** A player of the match data to whom a player account can be linked. */
export interface LibraryPlayer {
  player_id: string
  name: string
  /** The name of the team in the match. */
  team: string
  position: string
  shirt_number: number | null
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
  /** With `match_exists`: the match of the library. */
  match_id?: string
  /** With `invalid_file`. */
  issues?: FileIssue[]
}

export interface AdminMembership {
  membership_id: string
  team_id: string
  team_name: string
  role: Role
}

/** A user as the administrator sees it (FR-40). */
export interface AdminUser {
  user_id: string
  name: string
  email: string
  is_admin: boolean
  /** False after deactivation. */
  is_active: boolean
  memberships: AdminMembership[]
}

/** One team in the overview of the administrator (FR-41, FR-42). */
export interface TeamUsage {
  team_id: string
  name: string
  coaches: { name: string; email: string }[]
  members: number
  matches: number
  storage_bytes: number
  /** AI use of the asked month. */
  requests: number
  tokens: number
  cost_usd: number
  /** The limit that applies now, also when it is the default of the platform. */
  monthly_quota_usd: number
}

export interface PlatformUsage {
  active_users: number
  /** Most the AI may cost in a month for all teams together. */
  monthly_budget_usd: number
  teams: TeamUsage[]
}

export interface AssistantQuestion {
  team_id: string
  match_id: string
  question: string
}

/** One statistic an answer is based on (FR-25). */
export interface UsedStat {
  id: string
  name: string
  value: number
  unit: string
  match_id: string
  team: string | null
  player: string | null
}

export interface AssistantAnswer {
  request_id: string
  /** Plain text: never render it as Markdown or HTML. */
  answer: string
  status: 'answered' | 'no_data' | 'refused'
  used_stats: UsedStat[]
  used_tools: string[]
  /** `sample` is only used by the mock API. */
  model: string
  /** True when the local model wrote the answer (UC-11 A1). */
  fallback_used: boolean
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
  /** `-` when the source does not have it. */
  position: string
  shirt_number: number | null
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
  /** `foot` when the source does not say which one. */
  body_part: 'right_foot' | 'left_foot' | 'foot' | 'head' | 'other'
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

export interface PassNetworkFilter {
  side: Side
  period?: number
  /** Only the passes before the first substitution of the team. */
  until_substitution?: boolean
}

export interface PassNetworkData {
  /** Minute of the first substitution of the team; null when it made none. */
  first_substitution: number | null
  /** Average position of the actions and number of completed passes; same axes as `Shot`. */
  nodes: { player_id: string; x: number; y: number; passes: number }[]
  /** Completed passes between two players, in both directions; every pair is listed once. */
  links: { player_a: string; player_b: string; passes: number }[]
}

export type MetricId =
  | 'possession'
  | 'minutes'
  | 'passes'
  | 'passing_accuracy'
  | 'progressive_passes'
  | 'shots'
  | 'shots_on_target'
  | 'goals'
  | 'xg'
  | 'ppda'
  | 'field_tilt'
  // Only in the profiles of the scouting page.
  | 'defensive_actions'
  | 'clearances'
  | 'dribbles'
  | 'advance'
  | 'width'

/** Percentages are numbers from 0 to 100. Null or missing: not available. */
export type MetricValues = Partial<Record<MetricId, number | null>>

export interface MatchMetrics {
  teams: Record<Side, MetricValues>
  /** By player ID. */
  players: Record<string, MetricValues>
}

/** One player in one team of a season; the values are sums over the matches of the player (FR-12). */
export interface PlayerSeason extends MetricValues {
  player_id: string
  name: string
  team_name: string
  matches: number
}

export interface SeasonSummary {
  season_id: string
  label: string
  /** All matches of the season in the library. */
  matches: number
  /** By team, the most minutes first. */
  players: PlayerSeason[]
}

export type ReportType = 'post_match' | 'scouting'

/** One line of the report list (FR-28 to FR-31). */
export interface ReportSummary {
  report_id: string
  team_id: string
  type: ReportType
  /** The result of the match, or the name of the opponent. */
  title: string
  author: string | null
  created_at: string
  shared_with_players: boolean
}

export interface ReportShot {
  /** Index in `columns`: the team of the shot. */
  column: number
  /** Same axes as `Shot`. */
  x: number
  y: number
  outcome: Shot['outcome']
  xg: number | null
}

export interface ReportSections {
  summary: string[]
  /** The two teams of the match, or only the opponent. */
  columns: string[]
  /** One value for each column; null when it is not available. */
  key_metrics: { id: string; name: string; unit: string; values: (number | null)[] }[]
  shots_and_xg: string[]
  shots: ReportShot[]
  tactical_observations: string[]
}

export interface Report extends ReportSummary {
  match_ids: string[]
  sections: ReportSections
}

export type ReportRequest = { team_id: string } & (
  | { type: 'post_match'; match_id: string }
  | { type: 'scouting'; opponent_name: string }
)

export interface Opponent {
  name: string
  /** Matches of this opponent in the library of the team. */
  matches: number
}

export type ImportSource = 'statsbomb' | 'metrica' | 'idsse'

/** A match of an open data source (UC-04). */
export interface ImportOffer {
  source_match_id: string
  competition: string
  season: string | null
  /** Null when the source has no date; then the user enters it. */
  match_date: string | null
  home_team: string
  away_team: string
  home_score: number | null
  away_score: number | null
  /** Set when the team has the match already. */
  match_id: string | null
}

export interface ImportOffers {
  attribution: string
  /** Of all matches found; the list has at most 50. */
  total: number
  matches: ImportOffer[]
}

export interface ImportRequest {
  team_id: string
  season_id: string
  source: ImportSource
  source_match_id: string
  match_date?: string
}

export interface UploadRequest {
  team_id: string
  season_id: string
  home_team: string
  away_team: string
  match_date: string
  file: File
}

/** One problem of a rejected file (FR-07). */
export interface FileIssue {
  row: number | null
  field: string | null
  message: string
}

/** One import in the background (FR-08). */
export interface ImportJob {
  job_id: string
  team_id: string
  season_id: string
  source: ImportSource | 'upload'
  title: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  attempts: number
  max_attempts: number
  /** Also set while a failed attempt waits for the next one. */
  error_message: string | null
  /** Null until the match is stored, and again when it was deleted. */
  match_id: string | null
  requested_by: string | null
  created_at: string
  updated_at: string
  can_retry: boolean
}

export type Gender = 'female' | 'male'

/** One player in one season (backend/docs/scouting-api.md). */
export interface ScoutingPlayer {
  profile_id: string
  /** A match in the library of the team, or the shared pool of open data. */
  origin: 'library' | 'open_data'
  name: string
  team: string
  competition: string | null
  season: string
  gender: Gender | null
  position: string | null
  matches: number
  /** Null when the source has no line-ups. */
  minutes: number | null
  /** Sums over the season. */
  totals: MetricValues
  /** Values per 90 minutes and the usual place on the pitch; null when the player has too few minutes. */
  profile: MetricValues | null
}

export interface ScoutingPlayers {
  attribution: string
  /** Of all players found; the list has at most 50. */
  total: number
  players: ScoutingPlayer[]
}

export interface SimilarPlayer extends ScoutingPlayer {
  /** From 0 to 1, where 1 is the same profile; not a percentage. */
  score: number
}

export interface SimilarPlayers {
  attribution: string
  player: ScoutingPlayer
  similar: SimilarPlayer[]
}
