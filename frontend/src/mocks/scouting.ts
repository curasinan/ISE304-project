import { http, HttpResponse } from 'msw'
import type { Gender, MetricId, MetricValues, ScoutingPlayer } from '../api/types'
import { fail } from './handlers'
import { checkTeam, plain } from './imports'
import { FORMATION, MATCHES } from './matches'
import { createMetrics } from './passes'

/**
 * Stand-in for the scouting API (backend/docs/scouting-api.md). The players of the open data are invented, the players of
 * the library are counted from the sample matches.
 */

const ATTRIBUTION = 'Sample data of the mock API: all players and numbers are invented and not data of a source.'
const LISTED = 50
const MIN_MINUTES = 180
const MIN_SHARED = 6
const SUMS = ['passes', 'progressive_passes', 'shots', 'shots_on_target', 'goals', 'xg'] as const
const PER_90 = ['passes', 'progressive_passes', 'shots', 'xg', 'defensive_actions', 'clearances', 'dribbles'] as const

/** Rough spread of each measure, so that 10 passes and 0.1 xG can be compared. */
const SPREAD: Partial<Record<MetricId, number>> = {
  passes: 15,
  passing_accuracy: 8,
  progressive_passes: 2,
  shots: 1.2,
  xg: 0.15,
  defensive_actions: 1.5,
  clearances: 1.8,
  dribbles: 1.4,
  advance: 14,
  width: 6,
}
const MEASURES = Object.keys(SPREAD) as MetricId[]

const round = (value: number, digits = 2) => Number(value.toFixed(digits))

type PoolRow = [name: string, team: string, gender: Gender, position: string, minutes: number, ...values: number[]]

/** The values are in the order of MEASURES. */
const POOL: PoolRow[] = [
  ['Nilo Varga', 'Northland', 'male', 'GK', 2880, 27, 71, 0.4, 0, 0, 0.2, 0.9, 0, 9, 3],
  ['Tomas Lindqvist', 'Eastland', 'male', 'LCB', 2610, 55, 88, 4.1, 0.5, 0.05, 2.6, 4.4, 0.2, 34, 13],
  ['Joao Ferrim', 'Harbour City', 'male', 'RCB', 2430, 49, 84, 3.3, 0.7, 0.07, 2.9, 5.1, 0.1, 31, 14],
  ['Emil Castel', 'Westland', 'male', 'LB', 2250, 52, 80, 4.6, 0.4, 0.03, 3.4, 2.2, 1.1, 46, 26],
  ['Ruben Aldana', 'Southland', 'male', 'RB', 1980, 47, 78, 4.2, 0.6, 0.04, 3.1, 1.9, 1.6, 50, 27],
  ['Milo Brandt', 'Eastland', 'male', 'CDM', 2700, 63, 87, 5.8, 0.8, 0.05, 4.2, 1.6, 0.7, 47, 12],
  ['Pavel Orsini', 'Northland', 'male', 'LCM', 2340, 58, 85, 6.4, 1.4, 0.12, 2.4, 0.8, 1.5, 57, 14],
  ['Dario Keller', 'Harbour City', 'male', 'LW', 2160, 34, 76, 3.2, 2.6, 0.29, 1.2, 0.2, 4.3, 71, 22],
  ['Sven Okoro', 'Westland', 'male', 'CF', 2520, 21, 70, 1.4, 3.4, 0.48, 0.7, 0.5, 1.8, 72, 10],
  ['Clara Monteiro', 'Lagoon Women', 'female', 'RCB', 1890, 51, 82, 3.6, 0.4, 0.04, 2.7, 4, 0.2, 33, 14],
  ['Ida Norling', 'Lagoon Women', 'female', 'CM', 1710, 48, 81, 4.9, 1.2, 0.1, 2.8, 0.9, 1.3, 55, 13],
  ['Yuna Prado', 'Hillside Women', 'female', 'CF', 1980, 19, 72, 1.3, 3.1, 0.44, 0.8, 0.3, 2.2, 73, 11],
]

const OPEN_DATA = POOL.map(([name, team, gender, position, minutes, ...values], index): ScoutingPlayer => {
  const profile: MetricValues = Object.fromEntries(MEASURES.map((id, column) => [id, values[column]]))
  const totals: MetricValues = { passing_accuracy: profile.passing_accuracy }
  for (const id of PER_90) totals[id] = round(((profile[id] ?? 0) * minutes) / 90, id === 'xg' ? 2 : 0)
  totals.goals = Math.round(totals.xg ?? 0)
  totals.shots_on_target = Math.max(totals.goals, Math.round((totals.shots ?? 0) * 0.4))
  return {
    profile_id: `sample-player-${index + 1}`,
    origin: 'open_data',
    name,
    team,
    competition: gender === 'female' ? 'Sample Women’s League' : 'Sample League',
    season: '2024/2025',
    gender,
    position,
    matches: Math.ceil(minutes / 90),
    minutes,
    totals,
    profile,
  }
})

/** The players in the sample matches of the team, once per season. */
function libraryOf(teamId: string): ScoutingPlayer[] {
  const found = new Map<string, ScoutingPlayer>()
  for (const match of MATCHES.filter((m) => m.team_id === teamId)) {
    const { detail, season_id } = match
    const metrics = createMetrics(match)
    detail.players.forEach(({ player_id, name, side, position }, index) => {
      const profile_id = `${season_id}:${player_id}`
      const values = metrics.players[player_id]
      const old = found.get(profile_id)
      const totals: MetricValues = { defensive_actions: null, clearances: null, dribbles: null }
      for (const id of SUMS) {
        const parts = old ? [old.totals[id], values[id]] : [values[id]]
        // A part of the sum would look like the total.
        totals[id] = parts.some((part) => part == null) ? null : round(parts.reduce<number>((sum, part) => sum + part!, 0))
      }
      const passed = (part?: MetricValues) => ((part?.passes ?? 0) * (part?.passing_accuracy ?? 0)) / 100
      totals.passing_accuracy = totals.passes
        ? round(((passed(old?.totals) + passed(values)) / totals.passes) * 100, 1)
        : null
      const minutes = (old?.minutes ?? 0) + (values.minutes ?? 0)
      const [, x, y] = FORMATION[index % FORMATION.length]
      const profile: MetricValues = { passing_accuracy: totals.passing_accuracy, advance: x, width: Math.abs(y - 34) }
      for (const id of PER_90) profile[id] = totals[id] == null ? null : round((totals[id] * 90) / minutes)
      found.set(profile_id, {
        profile_id,
        origin: 'library',
        name,
        team: old?.team ?? (side === 'home' ? detail.home_team : detail.away_team),
        competition: null,
        season: detail.season_label,
        gender: null,
        position,
        matches: (old?.matches ?? 0) + 1,
        minutes,
        totals,
        profile: minutes < MIN_MINUTES ? null : profile,
      })
    })
  }
  return [...found.values()]
}

/** 1 / (1 + distance), like the backend; null with too few measures in common. */
function scoreOf(first: MetricValues, second: MetricValues) {
  const squares = MEASURES.flatMap((id) => {
    const [a, b] = [first[id], second[id]]
    return a == null || b == null ? [] : [((a - b) / SPREAD[id]!) ** 2]
  })
  if (squares.length < MIN_SHARED) return null
  return round(1 / (1 + Math.sqrt(squares.reduce((sum, square) => sum + square, 0) / squares.length)), 3)
}

/** The same person in another season; the ID of a library player is "season:player". */
const personOf = ({ profile_id }: ScoutingPlayer) => profile_id.split(':').at(-1)

export const scoutingHandlers = [
  http.get('*/api/scouting/players', ({ request }) => {
    const query = new URL(request.url).searchParams
    const teamId = query.get('team_id') ?? ''
    const { error } = checkTeam(request, teamId)
    if (error) return error
    const words = plain(query.get('search') ?? '').split(/\s+/)
    const players = [...libraryOf(teamId), ...OPEN_DATA].filter(({ name, team, competition, season }) => {
      const text = plain([name, team, competition, season].join(' '))
      return words.every((word) => text.includes(word))
    })
    return HttpResponse.json({ attribution: ATTRIBUTION, total: players.length, players: players.slice(0, LISTED) })
  }),

  http.get('*/api/scouting/players/:profileId/similar', ({ request, params }) => {
    const query = new URL(request.url).searchParams
    const teamId = query.get('team_id') ?? ''
    const { error } = checkTeam(request, teamId)
    if (error) return error
    const library = libraryOf(teamId)
    const player = [...library, ...OPEN_DATA].find(({ profile_id }) => profile_id === params.profileId)
    if (!player) return fail(404, 'player_not_found', 'This player does not exist.')
    const { profile } = player
    if (!profile) {
      const message = `This player has too few matches for a profile: at least ${MIN_MINUTES} minutes in one season are needed.`
      return fail(409, 'profile_missing', message)
    }
    const gender = query.get('gender') ?? player.gender
    const similar = [...library, ...OPEN_DATA.filter((other) => !gender || other.gender === gender)]
      .flatMap((other) => {
        const score = other.profile && personOf(other) !== personOf(player) ? scoreOf(profile, other.profile) : null
        return score === null ? [] : [{ ...other, score }]
      })
      .sort((a, b) => b.score - a.score)
      .slice(0, Number(query.get('k') ?? 5))
    return HttpResponse.json({ attribution: ATTRIBUTION, player, similar })
  }),
]
