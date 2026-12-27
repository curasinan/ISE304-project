import { delay, http, HttpResponse } from 'msw'
import type { AssistantAnswer, AssistantQuestion, Shot, Side, UsedStat } from '../api/types'
import { currentUser } from './handlers'
import { MATCHES, type MockMatch } from './matches'

/**
 * Stand-in for `POST /assistant/ask` (docs/contracts.md, section 5). No language model is involved: a few key words
 * choose a prepared sentence, and its numbers come from the sample matches.
 */

const ANSWER_MS = 1_500
const SLOW_ANSWER_MS = 20_000

/** A question that contains one of these words gets the error, so that every message can be looked at. */
const FAILURES: Record<string, [status: number, code: string]> = {
  '#session': [401, 'invalid_credentials'],
  '#quota': [402, 'quota_exceeded'],
  '#forbidden': [403, 'forbidden'],
  '#rejected': [502, 'provider_rejected'],
  '#ungrounded': [502, 'ungrounded_answer'],
  '#models': [503, 'all_models_failed'],
  '#metrics': [503, 'metrics_unavailable'],
}

const PRESSING: Record<Side, number> = { home: 9.8, away: 13.4 }
const FIELD_TILT: Record<Side, number> = { home: 57.3, away: 42.7 }

type Reply = Pick<AssistantAnswer, 'answer' | 'status' | 'used_stats' | 'used_tools'>

const fail = (status: number, code: string, message = 'Sample error.') =>
  HttpResponse.json({ error: { code, message } }, { status })

const noData = (answer: string, tool: string): Reply => ({
  answer,
  status: 'no_data',
  used_stats: [],
  used_tools: [tool],
})

function shotTotals(shots: Shot[]) {
  const goals = shots.filter((shot) => shot.outcome === 'goal').length
  return {
    shots: shots.length,
    onTarget: goals + shots.filter((shot) => shot.outcome === 'saved').length,
    goals,
    xg: Math.round(shots.reduce((sum, shot) => sum + (shot.xg ?? 0), 0) * 100) / 100,
    hasXg: shots.every((shot) => shot.xg !== null),
  }
}

function reply({ detail, shots }: MockMatch, teamName: string, question: string): Reply {
  const text = question.toLocaleLowerCase('en')
  const asks = (...words: string[]) => words.some((word) => text.includes(word))
  const own: Side = detail.home_team === teamName ? 'home' : 'away'
  const other: Side = own === 'home' ? 'away' : 'home'
  const names: Record<Side, string> = { home: detail.home_team, away: detail.away_team }
  const totals = (side: Side) => shotTotals(shots.filter((shot) => shot.side === side))
  const stat = (id: string, name: string, value: number, side: Side, unit = '', player: string | null = null): UsedStat => ({
    id,
    name,
    value,
    unit,
    match_id: detail.match_id,
    team: names[side],
    player,
  })

  if (asks('half', 'yarı', 'minute')) {
    return noData('The statistics are for the whole match. There are no values for a half or for single minutes.', 'team_metrics')
  }
  if (asks('kilomet', 'distance', 'sprint', ' run', 'koş')) {
    return noData('This match has event data only. Without tracking data nobody can say how far a player ran.', 'player_summary')
  }
  if (asks('possession', 'pass', 'topa sahip')) {
    return noData('The sample answers have no data about passes and possession.', 'team_metrics')
  }

  const player = detail.players.find(({ name }) => text.includes(name.toLocaleLowerCase('en')))
  if (player) {
    const { shots: count, goals, xg, hasXg } = shotTotals(shots.filter((shot) => shot.player_id === player.player_id))
    if (!hasXg) return noData(`The xG values of ${player.name} are not computed yet.`, 'player_summary')
    return {
      answer: `${player.name} had these numbers in the match: shots ${count}, goals ${goals}, xG ${xg}.`,
      status: 'answered',
      used_stats: [
        stat('shots', 'Shots', count, player.side, '', player.name),
        stat('goals', 'Goals', goals, player.side, '', player.name),
        stat('xg', 'xG', xg, player.side, '', player.name),
      ],
      used_tools: ['player_summary'],
    }
  }
  if (asks('press', 'ppda', 'baskı')) {
    const more = PRESSING[own] < PRESSING[other] ? own : other
    return {
      answer: `${names[more]} pressed more intensively. The PPDA of ${names[own]} was ${PRESSING[own]} and the PPDA of ${names[other]} was ${PRESSING[other]}.\n\nPPDA counts the passes a team allows before it makes a defensive action, so a lower value means more pressing.`,
      status: 'answered',
      used_stats: [stat('ppda', 'PPDA', PRESSING[own], own), stat('ppda', 'PPDA', PRESSING[other], other)],
      used_tools: ['compare_teams'],
    }
  }
  if (asks('tilt', 'territory', 'saha hakimiyeti')) {
    const more = FIELD_TILT[own] > FIELD_TILT[other] ? own : other
    return {
      answer: `${names[more]} played more in the attacking third: the field tilt was ${FIELD_TILT[own]}% for ${names[own]} and ${FIELD_TILT[other]}% for ${names[other]}.`,
      status: 'answered',
      used_stats: [
        stat('field_tilt', 'Field tilt', FIELD_TILT[own], own, '%'),
        stat('field_tilt', 'Field tilt', FIELD_TILT[other], other, '%'),
      ],
      used_tools: ['compare_teams'],
    }
  }
  if (asks('xg', 'chance', 'pozisyon')) {
    const [mine, theirs] = [totals(own), totals(other)]
    if (!mine.hasXg || !theirs.hasXg) return noData('The xG values of this match are not computed yet.', 'compare_teams')
    const better = mine.xg >= theirs.xg ? own : other
    return {
      answer: `${names[better]} had the better chances. The xG was ${mine.xg} for ${names[own]} and ${theirs.xg} for ${names[other]}.`,
      status: 'answered',
      used_stats: [stat('xg', 'xG', mine.xg, own), stat('xg', 'xG', theirs.xg, other)],
      used_tools: ['compare_teams'],
    }
  }
  if (asks('shot', 'goal', 'şut', 'gol')) {
    const { shots: count, onTarget, goals } = totals(own)
    return {
      answer: `${names[own]} had these numbers: shots ${count}, shots on target ${onTarget}, goals ${goals}.`,
      status: 'answered',
      used_stats: [
        stat('shots', 'Shots', count, own),
        stat('shots_on_target', 'Shots on target', onTarget, own),
        stat('goals', 'Goals', goals, own),
      ],
      used_tools: ['shots'],
    }
  }
  return {
    answer: 'I cannot answer this question from the statistics of this match.',
    status: 'refused',
    used_stats: [],
    used_tools: [],
  }
}

export const assistantHandlers = [
  http.post('*/assistant/ask', async ({ request }) => {
    const user = currentUser(request)
    if (!user) return fail(401, 'invalid_credentials', 'The token is missing or not valid.')
    const { team_id, match_id, question } = (await request.json()) as AssistantQuestion
    const membership = user.memberships.find((m) => m.team_id === team_id)
    const match = MATCHES.find((m) => m.detail.match_id === match_id && m.team_id === team_id)
    if (!membership || membership.role === 'player' || !match) {
      return fail(403, 'forbidden', 'You may not ask about this match.')
    }

    if (import.meta.env.MODE !== 'test') await delay(question.includes('#slow') ? SLOW_ANSWER_MS : ANSWER_MS)
    const failure = Object.keys(FAILURES).find((word) => question.includes(word))
    if (failure) return fail(...FAILURES[failure])

    const body: AssistantAnswer = {
      request_id: crypto.randomUUID(),
      ...reply(match, membership.team_name, question),
      model: 'sample',
      fallback_used: question.includes('#fallback'),
    }
    return HttpResponse.json(body)
  }),
]
