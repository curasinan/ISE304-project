/**
 * Writes app/sample/matches.json: the invented matches of the web client as events. The line-ups,
 * shots and passes are the ones of frontend/src/mocks, so both show nearly the same numbers.
 * Only needed when those samples change. From the folder backend, after "npm ci" in frontend:
 *   ../frontend/node_modules/.bin/rolldown scripts/build_sample.ts --file /tmp/build_sample.mjs
 *   node /tmp/build_sample.mjs > app/sample/matches.json
 */
import { createRandom, FORMATION, MATCHES, type MockMatch } from '../../frontend/src/mocks/matches'
import { createMetrics } from '../../frontend/src/mocks/passes'

type Side = 'home' | 'away'
const SUBSTITUTION = { home: 62, away: 58 }
const PPDA = { home: 9.8, away: 13.4 }
const noise = createRandom(2026)
const spread = (width: number) => (noise() + noise() + noise() - 1.5) * width
const clamp = (v: number, max: number) => Math.round(Math.min(Math.max(v, 0.5), max - 0.5) * 10) / 10
const goalDistance = (x: number, y: number) => Math.hypot(105 - x, 34 - y)

function place(index: number, side: Side) {
  const [, x, y] = FORMATION[index]
  return side === 'home' ? { x, y } : { x: x - 3 + (index % 3) * 2, y: y + 2 - (index % 4) }
}

/** Tries places near the two players until the pass is progressive, or not, as the sample says. */
function between(from: number, to: number, side: Side, progressive: boolean) {
  const a = place(from, side)
  const b = place(to, side)
  let points = [0, 0, 0, 0]
  for (let n = 0; n < 4000; n += 1) {
    const reach = 1 + n / 400
    points = [
      clamp(a.x + spread(30 * reach), 105), clamp(a.y + spread(14 * reach), 68),
      clamp(b.x + spread(30 * reach), 105), clamp(b.y + spread(14 * reach), 68),
    ]
    const closer = goalDistance(points[2], points[3]) <= 0.75 * goalDistance(points[0], points[1])
    if (closer === progressive) return points
  }
  throw new Error('no place found')
}

function toEvents(match: MockMatch) {
  const { detail, shots } = match
  const random = createRandom(1959) // the same seed and order as createPasses in mocks/passes.ts
  const events: Record<string, unknown>[] = shots.map((s) => ({
    side: s.side, player: s.player_id, period: s.period, minute: s.minute, type: 'shot',
    outcome: s.outcome, x: s.x, y: s.y, body_part: s.body_part, situation: s.situation, xg: s.xg,
  }))
  const zone = { home: 0, away: 0 }
  for (const side of ['home', 'away'] as const) {
    const team = detail.players.filter((p) => p.side === side)
    team.forEach((player, index) => {
      const from = place(index, side)
      const weights = team.map((_, other) => {
        if (other === index) return 0
        const to = place(other, side)
        return Math.exp(-Math.hypot(to.x - from.x, to.y - from.y) / 11) * (0.4 + random())
      })
      const total = weights.reduce((sum, w) => sum + w, 0)
      const accuracy = 0.72 + random() * 0.2
      const attempts = Math.round(FORMATION[index][3] * (side === 'home' ? 0.62 : 0.5))
      for (let n = 0; n < attempts; n += 1) {
        let rest = random() * total
        const to = weights.findIndex((w) => (rest -= w) < 0)
        const minute = Math.ceil(random() * 90)
        const complete = random() < accuracy
        const progressive = random() < 0.15
        const [x, y, end_x, end_y] = between(index, to, side, progressive)
        if (x <= 63) zone[side] += 1
        events.push({
          side, player: player.player_id, recipient: complete ? team[to].player_id : undefined,
          period: minute <= 45 ? 1 : 2, minute, type: 'pass', outcome: complete ? 'complete' : 'incomplete',
          x, y, end_x, end_y, situation: 'open_play',
        })
      }
    })
  }
  for (const side of ['home', 'away'] as const) {
    const team = detail.players.filter((p) => p.side === side)
    const count = Math.round(zone[side === 'home' ? 'away' : 'home'] / PPDA[side])
    for (let n = 0; n < count; n += 1) {
      const index = 5 + (n % 6)
      const minute = Math.ceil(noise() * 90)
      events.push({
        side, player: team[index].player_id, period: minute <= 45 ? 1 : 2, minute,
        type: ['tackle', 'interception', 'challenge', 'foul'][n % 4],
        x: Math.max(43, clamp(place(index, side).x + spread(20), 105)), y: clamp(place(index, side).y + spread(16), 68),
      })
    }
    events.push({ side, period: 2, minute: SUBSTITUTION[side], type: 'substitution' })
  }
  // The copied order of random numbers has to give the passes of the web client.
  const mock = createMetrics(match)
  for (const side of ['home', 'away'] as const) {
    const passes = events.filter((e) => e.type === 'pass' && e.side === side)
    if (passes.length !== mock.teams[side].passes) throw new Error('the passes differ from the mock')
  }
  return events
}

const seasons = [
  { season_id: 'season-2025', label: '2025/26' },
  { season_id: 'season-2026', label: '2026/27' },
]
const matches = MATCHES.map((match) => ({
  season_id: match.season_id,
  ...match.detail,
  events: toEvents(match),
}))
const head = JSON.stringify({ team: { team_id: 'team-itu', name: 'ITU Football' }, seasons })
const body = matches.map(({ events, ...match }) =>
  `${JSON.stringify(match).slice(0, -1)},"events":[\n${events.map((e) => JSON.stringify(e)).join(',\n')}\n]}`)
console.log(`${head.slice(0, -1)},"matches":[\n${body.join(',\n')}\n]}`)
