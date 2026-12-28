import type { HeatmapData, HeatmapFilter, MatchDetail, MatchPlayer, Shot, Side } from '../api/types'

/** Invented sample matches. The first one has the numbers of screen UI-05 in the Requirements Analysis. */

export interface MockMatch {
  team_id: string
  season_id: string
  detail: MatchDetail
  shots: Shot[]
}

interface Action {
  player_id: string
  side: Side
  period: number
  x: number
  y: number
}

/** Position, average place on the pitch and number of actions, in line-up order. */
export const FORMATION: [position: string, x: number, y: number, actions: number][] = [
  ['GK', 9, 34, 38],
  ['LB', 40, 9, 112],
  ['CB', 30, 25, 84],
  ['CB', 30, 43, 88],
  ['RB', 44, 59, 96],
  ['DM', 45, 34, 104],
  ['CM', 57, 24, 98],
  ['CM', 58, 45, 91],
  ['LW', 72, 12, 67],
  ['ST', 84, 34, 49],
  ['RW', 74, 56, 71],
]

const ITU = [
  ['player-1', 'Emre Şahin'],
  ['player-3', 'Can Aydın'],
  ['player-4', 'Burak Yalçın'],
  ['player-5', 'Oğuz İnan'],
  ['player-2', 'Ege Işık'],
  ['player-6', 'Kaan Özdemir'],
  ['player-8', 'Deniz Arslan'],
  ['player-10', 'Arda Çelik'],
  ['player-11', 'Yiğit Koç'],
  ['player-9', 'Barış Güneş'],
  ['player-7', 'Tolga Uçar'],
]

const OPPONENT = [
  ['opponent-1', 'Serkan Acar'],
  ['opponent-3', 'Onur Bilgin'],
  ['opponent-4', 'Hakan Taş'],
  ['opponent-5', 'Volkan Er'],
  ['opponent-2', 'Koray Ünal'],
  ['opponent-6', 'Levent Kurt'],
  ['opponent-8', 'Ozan Duman'],
  ['opponent-10', 'İlker Şen'],
  ['opponent-11', 'Cem Aksoy'],
  ['opponent-9', 'Efe Gür'],
  ['opponent-7', 'Uğur Balcı'],
]

function lineUp(names: string[][], side: Side): MatchPlayer[] {
  return names.map(([player_id, name], index) => ({
    player_id,
    name,
    side,
    position: FORMATION[index][0],
    shirt_number: Number(player_id.split('-')[1]),
  }))
}

type ShotRow = [
  player: number,
  period: number,
  minute: number,
  x: number,
  y: number,
  xg: number,
  outcome: Shot['outcome'],
  body: Shot['body_part'],
  situation: Shot['situation'],
]

const ITU_SHOTS: ShotRow[] = [
  [8, 1, 6, 92.9, 18, 0.07, 'off_target', 'left_foot', 'open_play'],
  [6, 1, 14, 81.9, 30, 0.06, 'blocked', 'right_foot', 'open_play'],
  [9, 1, 21, 97.1, 29, 0.11, 'saved', 'head', 'corner'],
  [2, 1, 22, 97.9, 31, 0.08, 'off_target', 'head', 'corner'],
  [9, 1, 34, 94, 33, 0.31, 'goal', 'right_foot', 'open_play'],
  [7, 1, 39, 90, 40, 0.05, 'blocked', 'right_foot', 'open_play'],
  [6, 1, 44, 87.9, 28, 0.08, 'saved', 'left_foot', 'free_kick'],
  [8, 2, 49, 90.9, 22, 0.12, 'off_target', 'right_foot', 'open_play'],
  [7, 2, 55, 89, 34, 0.22, 'goal', 'right_foot', 'open_play'],
  [5, 2, 58, 77, 36, 0.04, 'off_target', 'right_foot', 'open_play'],
  [9, 2, 67, 98.9, 37, 0.14, 'saved', 'head', 'open_play'],
  [10, 2, 72, 84, 44, 0.13, 'blocked', 'left_foot', 'open_play'],
  [10, 2, 80, 98.9, 46, 0.12, 'saved', 'right_foot', 'open_play'],
  [4, 2, 88, 96, 50, 0.09, 'off_target', 'right_foot', 'open_play'],
]

const KADIKOY_SHOTS: ShotRow[] = [
  [6, 1, 18, 81, 22, 0.05, 'off_target', 'right_foot', 'open_play'],
  [9, 1, 29, 90, 28, 0.18, 'saved', 'left_foot', 'open_play'],
  [7, 1, 41, 86, 35, 0.15, 'blocked', 'right_foot', 'free_kick'],
  [8, 2, 47, 97.1, 41, 0.21, 'off_target', 'left_foot', 'open_play'],
  [10, 2, 52, 92, 44, 0.22, 'blocked', 'right_foot', 'open_play'],
  [9, 2, 63, 98.6, 36, 0.48, 'goal', 'right_foot', 'open_play'],
  [9, 2, 69, 93.4, 34, 0.45, 'saved', 'right_foot', 'open_play'],
  [2, 2, 74, 98, 24, 0.31, 'post', 'head', 'corner'],
  [8, 2, 79, 95, 28, 0.24, 'saved', 'left_foot', 'open_play'],
  [7, 2, 84, 88, 46, 0.09, 'blocked', 'right_foot', 'open_play'],
  [6, 2, 90, 84, 16, 0.1, 'off_target', 'left_foot', 'open_play'],
]

function toShots(matchId: string, players: MatchPlayer[], side: Side, rows: ShotRow[], withXg = true): Shot[] {
  const team = players.filter((player) => player.side === side)
  return rows.map(([index, period, minute, x, y, xg, outcome, body_part, situation]) => ({
    event_id: `${matchId}-${side}-${minute}`,
    side,
    player_id: team[index].player_id,
    player_name: team[index].name,
    period,
    minute,
    x,
    y,
    body_part,
    situation,
    outcome,
    xg: withXg ? xg : null,
  }))
}

const kadikoyPlayers = [...lineUp(ITU, 'home'), ...lineUp(OPPONENT, 'away')]
const modaPlayers = [...lineUp(OPPONENT, 'home'), ...lineUp(ITU, 'away')]

export const MATCHES: MockMatch[] = [
  {
    team_id: 'team-itu',
    season_id: 'season-2026',
    detail: {
      match_id: 'match-kadikoy',
      match_date: '2026-12-06',
      season_label: '2026/27',
      home_team: 'ITU Football',
      away_team: 'Kadıköy United',
      home_score: 2,
      away_score: 1,
      source: 'sample',
      has_tracking: false,
      periods: [1, 2],
      players: kadikoyPlayers,
    },
    shots: [
      ...toShots('match-kadikoy', kadikoyPlayers, 'home', ITU_SHOTS),
      ...toShots('match-kadikoy', kadikoyPlayers, 'away', KADIKOY_SHOTS),
    ],
  },
  {
    // The xG values of this match are still being computed (UC-08 E1).
    team_id: 'team-itu',
    season_id: 'season-2026',
    detail: {
      match_id: 'match-moda',
      match_date: '2026-11-22',
      season_label: '2026/27',
      home_team: 'Moda Athletic',
      away_team: 'ITU Football',
      home_score: 0,
      away_score: 1,
      source: 'sample',
      has_tracking: false,
      periods: [1, 2],
      players: modaPlayers,
    },
    shots: [
      ...toShots('match-moda', modaPlayers, 'home', KADIKOY_SHOTS.slice(0, 3), false),
      ...toShots('match-moda', modaPlayers, 'away', ITU_SHOTS.slice(0, 6), false),
    ],
  },
  {
    team_id: 'team-itu',
    season_id: 'season-2025',
    detail: {
      match_id: 'match-galata',
      match_date: '2026-04-18',
      season_label: '2025/26',
      home_team: 'ITU Football',
      away_team: 'Galata Rovers',
      home_score: 1,
      away_score: 0,
      source: 'sample',
      has_tracking: false,
      periods: [1, 2],
      players: kadikoyPlayers,
    },
    shots: toShots('match-galata', kadikoyPlayers, 'home', ITU_SHOTS.slice(4, 5)),
  },
]

interface ImportedMatch {
  match_id: string
  team_id: string
  season_id: string
  season_label: string
  match_date: string
  home_team: string
  away_team: string
}

/** Adds the match of a finished import. Its players and events are always the same invented ones, with the score 2 - 1. */
export function addImportedMatch({ team_id, season_id, ...match }: ImportedMatch) {
  if (MATCHES.some(({ detail }) => detail.match_id === match.match_id)) return
  const players = kadikoyPlayers.map((player) => ({ ...player, player_id: `${match.match_id}-${player.player_id}` }))
  MATCHES.push({
    team_id,
    season_id,
    detail: { ...match, home_score: 2, away_score: 1, source: 'sample', has_tracking: false, periods: [1, 2], players },
    shots: [
      ...toShots(match.match_id, players, 'home', ITU_SHOTS),
      ...toShots(match.match_id, players, 'away', KADIKOY_SHOTS),
    ],
  })
}

/** Repeatable random numbers, so that the sample data never change. */
export function createRandom(seed: number) {
  let state = seed
  return () => {
    state = (state * 16807) % 2147483647
    return state / 2147483647
  }
}

const clamp = (value: number, max: number) => Math.min(Math.max(value, 0), max - 0.01)

function createActions(players: MatchPlayer[]): Action[] {
  const random = createRandom(304)
  const spread = (width: number) => (random() + random() + random() - 1.5) * width
  return players.flatMap(({ player_id, side }, index) => {
    const [, x, y, actions] = FORMATION[index % FORMATION.length]
    return Array.from({ length: actions }, (_, n) => ({
      player_id,
      side,
      period: n % 2 === 0 ? 1 : 2,
      x: clamp(x + spread(36), 105),
      y: clamp(y + spread(16), 68),
    }))
  })
}

const COLUMNS = 21
const ROWS = 14

export function createHeatmap({ detail }: MockMatch, { side, player_id, period }: HeatmapFilter): HeatmapData {
  const actions = createActions(detail.players).filter(
    (action) =>
      action.side === side &&
      (!player_id || action.player_id === player_id) &&
      (!period || action.period === period),
  )
  const counts = Array.from({ length: ROWS }, () => Array<number>(COLUMNS).fill(0))
  for (const { x, y } of actions) counts[Math.floor((y / 68) * ROWS)][Math.floor((x / 105) * COLUMNS)] += 1
  return { events: actions.length, counts }
}
