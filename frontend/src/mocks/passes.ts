import type {
  MatchMetrics,
  MetricId,
  MetricValues,
  PassNetworkData,
  PassNetworkFilter,
  PlayerSeason,
  Shot,
  Side,
} from '../api/types'
import { createRandom, FORMATION, type MockMatch } from './matches'

/** Invented passes; the pass network and the metrics are both counted from them. */
interface Pass {
  side: Side
  from: string
  to: string
  minute: number
  completed: boolean
  progressive: boolean
}

const FIRST_SUBSTITUTION: Record<Side, number> = { home: 62, away: 58 }

/** Average place of a player; the two teams do not stand in exactly the same shape. */
function place(index: number, side: Side) {
  const [, x, y] = FORMATION[index]
  return side === 'home' ? { x, y } : { x: x - 3 + (index % 3) * 2, y: y + 2 - (index % 4) }
}

function createPasses({ detail }: MockMatch): Pass[] {
  const random = createRandom(1959)
  return (['home', 'away'] as const).flatMap((side) => {
    const team = detail.players.filter((player) => player.side === side)
    return team.flatMap((player, index) => {
      const from = place(index, side)
      // Players pass mostly to team-mates who stand near them.
      const weights = team.map((_, other) => {
        if (other === index) return 0
        const to = place(other, side)
        return Math.exp(-Math.hypot(to.x - from.x, to.y - from.y) / 11) * (0.4 + random())
      })
      const total = weights.reduce((sum, weight) => sum + weight, 0)
      const accuracy = 0.72 + random() * 0.2
      const attempts = Math.round(FORMATION[index][3] * (side === 'home' ? 0.62 : 0.5))
      return Array.from({ length: attempts }, () => {
        let rest = random() * total
        const to = weights.findIndex((weight) => (rest -= weight) < 0)
        return {
          side,
          from: player.player_id,
          to: team[to].player_id,
          minute: Math.ceil(random() * 90),
          completed: random() < accuracy,
          progressive: random() < 0.15,
        }
      })
    })
  })
}

export function createPassNetwork(match: MockMatch, filter: PassNetworkFilter): PassNetworkData {
  const { side, period, until_substitution } = filter
  const passes = createPasses(match).filter(
    ({ minute, ...pass }) =>
      pass.side === side &&
      pass.completed &&
      (!period || (minute <= 45 ? 1 : 2) === period) &&
      (!until_substitution || minute < FIRST_SUBSTITUTION[side]),
  )
  const team = match.detail.players.filter((player) => player.side === side)
  return {
    first_substitution: FIRST_SUBSTITUTION[side],
    nodes: team.map(({ player_id }, index) => ({
      player_id,
      ...place(index, side),
      passes: passes.filter((pass) => pass.from === player_id).length,
    })),
    links: team
      .flatMap(({ player_id: player_a }, index) =>
        team.slice(index + 1).map(({ player_id: player_b }) => ({
          player_a,
          player_b,
          passes: passes.filter(
            ({ from, to }) => (from === player_a && to === player_b) || (from === player_b && to === player_a),
          ).length,
        })),
      )
      .filter((link) => link.passes > 0),
  }
}

const percent = (part: number, whole: number) => (whole === 0 ? null : Math.round((part / whole) * 1000) / 10)

function shotMetrics(shots: Shot[]): MetricValues {
  const goals = shots.filter((shot) => shot.outcome === 'goal').length
  const xg = shots.reduce((sum, shot) => sum + (shot.xg ?? 0), 0)
  return {
    shots: shots.length,
    shots_on_target: goals + shots.filter((shot) => shot.outcome === 'saved').length,
    goals,
    xg: shots.some((shot) => shot.xg === null) ? null : Math.round(xg * 100) / 100,
  }
}

function passMetrics(passes: Pass[]): MetricValues {
  const completed = passes.filter((pass) => pass.completed)
  return {
    passes: passes.length,
    passing_accuracy: percent(completed.length, passes.length),
    progressive_passes: completed.filter((pass) => pass.progressive).length,
  }
}

export function createMetrics(match: MockMatch): MatchMetrics {
  const passes = createPasses(match)
  const team = (side: Side, others: MetricValues): MetricValues => {
    const own = passes.filter((pass) => pass.side === side)
    return {
      possession: percent(own.length, passes.length),
      ...passMetrics(own),
      ...shotMetrics(match.shots.filter((shot) => shot.side === side)),
      ...others,
    }
  }
  return {
    teams: { home: team('home', { ppda: 9.8, field_tilt: 57.3 }), away: team('away', { ppda: 13.4, field_tilt: 42.7 }) },
    players: Object.fromEntries(
      match.detail.players.map(({ player_id }) => [
        player_id,
        {
          minutes: 90,
          ...passMetrics(passes.filter((pass) => pass.from === player_id)),
          ...shotMetrics(match.shots.filter((shot) => shot.player_id === player_id)),
        },
      ]),
    ),
  }
}

const SUMS = ['minutes', 'passes', 'progressive_passes', 'shots', 'shots_on_target', 'goals', 'xg'] as const

/** The sums of each player over these matches, with one row for each team of the player (FR-12). */
export function createPlayerSeasons(matches: MockMatch[]): PlayerSeason[] {
  const found = new Map<string, { player: Pick<PlayerSeason, 'player_id' | 'name' | 'team_name'>; parts: MetricValues[] }>()
  for (const match of matches) {
    const { players, home_team, away_team } = match.detail
    const metrics = createMetrics(match)
    for (const { player_id, name, side } of players) {
      const team_name = side === 'home' ? home_team : away_team
      const row = found.get(`${team_name}:${player_id}`) ?? { player: { player_id, name, team_name }, parts: [] }
      row.parts.push(metrics.players[player_id])
      found.set(`${team_name}:${player_id}`, row)
    }
  }
  return [...found.values()]
    .map(({ player, parts }) => {
      // A part of the sum would look like the total.
      const total = (id: MetricId) =>
        parts.some((part) => part[id] == null) ? null : parts.reduce((sum, part) => sum + part[id]!, 0)
      const sums: MetricValues = Object.fromEntries(SUMS.map((id) => [id, total(id)]))
      const completed = parts.reduce((sum, part) => sum + ((part.passes ?? 0) * (part.passing_accuracy ?? 0)) / 100, 0)
      return {
        ...player,
        matches: parts.length,
        ...sums,
        passing_accuracy: percent(completed, sums.passes ?? 0),
        xg: sums.xg == null ? null : Math.round(sums.xg * 100) / 100,
      }
    })
    .sort(
      (a, b) =>
        a.team_name.localeCompare(b.team_name) || (b.minutes ?? 0) - (a.minutes ?? 0) || a.name.localeCompare(b.name),
    )
}
