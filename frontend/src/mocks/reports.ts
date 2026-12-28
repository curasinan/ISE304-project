import { http, HttpResponse } from 'msw'
import type {
  MetricId,
  Opponent,
  Report,
  ReportRequest,
  ReportSections,
  ReportShot,
  Role,
  Shot,
  Side,
} from '../api/types'
import { currentUser, fail, unauthorized } from './handlers'
import { MATCHES, type MockMatch } from './matches'
import { createMetrics } from './passes'

/**
 * Stand-in for the report API of the backend. Its sentences are shorter than the real ones (backend/app/report_text.py),
 * and their numbers come from the sample matches.
 */

const STORAGE_KEY = 'tacticlens.mock-reports'
const STAFF: Role[] = ['coach', 'analyst']
const EVERYBODY: Role[] = ['coach', 'analyst', 'player']

const KEY_METRICS: [id: MetricId, name: string, unit: string][] = [
  ['possession', 'Possession', '%'],
  ['passes', 'Passes', ''],
  ['passing_accuracy', 'Passing accuracy', '%'],
  ['progressive_passes', 'Progressive passes', ''],
  ['shots', 'Shots', ''],
  ['shots_on_target', 'Shots on target', ''],
  ['goals', 'Goals', ''],
  ['xg', 'Expected goals (xG)', ''],
  ['ppda', 'PPDA', ''],
  ['field_tilt', 'Field tilt', '%'],
]

const nameOf = ({ detail }: MockMatch, side: Side) => (side === 'home' ? detail.home_team : detail.away_team)
const show = (value: number | null | undefined) => value ?? 'not available'
const toReportShot = (column: number, { x, y, outcome, xg }: Shot): ReportShot => ({ column, x, y, outcome, xg })

function postMatch(match: MockMatch): ReportSections {
  const { home, away } = createMetrics(match).teams
  const [homeName, awayName] = [nameOf(match, 'home'), nameOf(match, 'away')]
  const pressing = (home.ppda ?? 0) < (away.ppda ?? 0) ? homeName : awayName
  return {
    summary: [
      `${homeName} – ${awayName} ended ${match.detail.home_score}-${match.detail.away_score} on ${match.detail.match_date}.`,
      `${homeName} had ${home.possession}% of the passes (possession), ${awayName} ${away.possession}%.`,
    ],
    columns: [homeName, awayName],
    key_metrics: KEY_METRICS.map(([id, name, unit]) => ({ id, name, unit, values: [home[id] ?? null, away[id] ?? null] })),
    shots_and_xg: [
      `${homeName}: ${home.shots} shots, ${home.shots_on_target} on target, xG ${show(home.xg)}.`,
      `${awayName}: ${away.shots} shots, ${away.shots_on_target} on target, xG ${show(away.xg)}.`,
    ],
    shots: match.shots.map((shot) => toReportShot(shot.side === 'home' ? 0 : 1, shot)),
    tactical_observations: [`${pressing} pressed more intensively: PPDA ${home.ppda} against ${away.ppda}.`],
  }
}

function scouting(opponent: string, matches: MockMatch[]): ReportSections {
  const played = matches.map((match) => {
    const side: Side = nameOf(match, 'home') === opponent ? 'home' : 'away'
    return { metrics: createMetrics(match).teams[side], shots: match.shots.filter((shot) => shot.side === side) }
  })
  const average = (id: MetricId) => {
    const values = played.flatMap(({ metrics }) => metrics[id] ?? [])
    return values.length > 0 ? Math.round((values.reduce((a, b) => a + b, 0) / values.length) * 100) / 100 : null
  }
  return {
    summary: [
      `This report uses ${matches.length === 1 ? '1 match' : `${matches.length} matches`} of ${opponent} from the team's library.`,
    ],
    columns: [opponent],
    key_metrics: KEY_METRICS.map(([id, name, unit]) => ({ id, name, unit, values: [average(id)] })),
    shots_and_xg: [`${opponent} takes ${average('shots')} shots per match, ${average('shots_on_target')} of them on target.`],
    shots: played.flatMap(({ shots }) => shots.map((shot) => toReportShot(0, shot))),
    tactical_observations: [`PPDA of ${opponent}: ${average('ppda')} (a lower value means more pressing).`],
  }
}

const libraryOf = (teamId: string) => MATCHES.filter((match) => match.team_id === teamId)
const matchesOf = (teamId: string, opponent: string) =>
  libraryOf(teamId).filter(({ detail }) => [detail.home_team, detail.away_team].includes(opponent))

/** Undefined when the library has no match for the request. */
function createReport(request: ReportRequest, author: string, created: Date): Report | undefined {
  const matches =
    request.type === 'post_match'
      ? libraryOf(request.team_id).filter(({ detail }) => detail.match_id === request.match_id)
      : matchesOf(request.team_id, request.opponent_name)
  if (matches.length === 0) return undefined
  const { home_team, away_team, home_score, away_score } = matches[0].detail
  const isPostMatch = request.type === 'post_match'
  return {
    report_id: crypto.randomUUID(),
    team_id: request.team_id,
    type: request.type,
    title: isPostMatch ? `${home_team} ${home_score}-${away_score} ${away_team}` : request.opponent_name,
    author,
    created_at: created.toISOString(),
    shared_with_players: false,
    match_ids: matches.map(({ detail }) => detail.match_id),
    sections: isPostMatch ? postMatch(matches[0]) : scouting(request.opponent_name, matches),
  }
}

function createSeed(): Report[] {
  const team_id = 'team-itu'
  const post = createReport(
    { team_id, type: 'post_match', match_id: 'match-kadikoy' },
    'Murat Kaya',
    new Date('2026-12-07T09:02:00'),
  )!
  const scout = createReport(
    { team_id, type: 'scouting', opponent_name: 'Moda Athletic' },
    'Selin Ateş',
    new Date('2026-12-04T16:40:00'),
  )!
  return [
    { ...post, report_id: 'report-kadikoy', shared_with_players: true },
    { ...scout, report_id: 'report-moda' },
  ]
}

function load(): Report[] {
  const stored = localStorage.getItem(STORAGE_KEY)
  return stored ? (JSON.parse(stored) as Report[]) : createSeed()
}

const save = (reports: Report[]) => localStorage.setItem(STORAGE_KEY, JSON.stringify(reports))

const toSummary = ({ match_ids: _matches, sections: _sections, ...summary }: Report) => summary

/** The role in the team, or the error for a user who has none of the roles. */
function checkRole(request: Request, teamId: string | null, roles: Role[]) {
  const user = currentUser(request)
  if (!user) return { error: unauthorized() }
  const role = user.memberships.find((m) => m.team_id === teamId)?.role
  if (!role || !roles.includes(role)) return { error: fail(403, 'forbidden', 'Your role does not include this.') }
  return { user, role }
}

/** The report, or the error for a user who may not see or change it. */
function findReport(request: Request, reportId: unknown, roles: Role[]) {
  const missing = () => fail(404, 'report_not_found', 'This report does not exist.')
  const reports = load()
  const report = reports.find((r) => r.report_id === reportId)
  if (!report) return { error: missing() }
  const { role, error } = checkRole(request, report.team_id, roles)
  if (error) return { error }
  if (role === 'player' && !report.shared_with_players) return { error: missing() }
  return { report, reports }
}

/** A PDF of one page that says that it is only a sample. */
function samplePdf() {
  const text =
    'BT /F1 20 Tf 60 760 Td (TacticLens - sample file) Tj /F1 12 Tf 0 -30 Td (The server makes the real PDF of a report.) Tj ET'
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${text.length} >>\nstream\n${text}\nendstream`,
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
  ]
  let body = '%PDF-1.4\n'
  const offsets = objects.map((object, index) => {
    const offset = body.length
    body += `${index + 1} 0 obj\n${object}\nendobj\n`
    return `${String(offset).padStart(10, '0')} 00000 n \n`
  })
  const size = objects.length + 1
  return `${body}xref\n0 ${size}\n0000000000 65535 f \n${offsets.join('')}trailer\n<< /Size ${size} /Root 1 0 R >>\nstartxref\n${body.length}\n%%EOF\n`
}

export const reportHandlers = [
  http.get('*/api/teams/:teamId/opponents', ({ request, params }) => {
    const teamId = String(params.teamId)
    const { user, error } = checkRole(request, teamId, STAFF)
    if (error) return error
    const team = user.memberships.find((m) => m.team_id === teamId)?.team_name
    const names = new Set(libraryOf(teamId).flatMap(({ detail }) => [detail.home_team, detail.away_team]))
    const opponents: Opponent[] = [...names]
      .filter((name) => name !== team)
      .sort((a, b) => a.localeCompare(b, 'tr'))
      .map((name) => ({ name, matches: matchesOf(teamId, name).length }))
    return HttpResponse.json(opponents)
  }),

  http.get('*/api/reports', ({ request }) => {
    const teamId = new URL(request.url).searchParams.get('team_id')
    const { role, error } = checkRole(request, teamId, EVERYBODY)
    if (error) return error
    const reports = load().filter((r) => r.team_id === teamId && (role !== 'player' || r.shared_with_players))
    return HttpResponse.json(reports.map(toSummary))
  }),

  http.post('*/api/reports', async ({ request }) => {
    const body = (await request.clone().json()) as ReportRequest
    const { user, error } = checkRole(request, body.team_id, STAFF)
    if (error) return error
    const report = createReport(body, user.name, new Date())
    if (!report) {
      return body.type === 'post_match'
        ? fail(404, 'match_not_found', 'This match does not exist.', 'match_id')
        : fail(409, 'no_matches_of_opponent', 'Your library has no match of this opponent. Import one first.')
    }
    save([report, ...load()])
    return HttpResponse.json(report, { status: 201 })
  }),

  http.get('*/api/reports/:reportId', ({ request, params }) => {
    const { report, error } = findReport(request, params.reportId, EVERYBODY)
    return error ?? HttpResponse.json(report)
  }),

  http.get('*/api/reports/:reportId/pdf', ({ request, params }) => {
    const { report, error } = findReport(request, params.reportId, EVERYBODY)
    if (error) return error
    return new HttpResponse(samplePdf(), {
      headers: {
        'Content-Type': 'application/pdf',
        'Content-Disposition': `attachment; filename="sample-${report.type.replace('_', '-')}-report.pdf"`,
      },
    })
  }),

  http.patch('*/api/reports/:reportId', async ({ request, params }) => {
    const { report, reports, error } = findReport(request, params.reportId, ['coach'])
    if (error) return error
    report.shared_with_players = ((await request.json()) as Pick<Report, 'shared_with_players'>).shared_with_players
    save(reports)
    return HttpResponse.json(toSummary(report))
  }),

  http.delete('*/api/reports/:reportId', ({ request, params }) => {
    const { report, reports, error } = findReport(request, params.reportId, ['coach'])
    if (error) return error
    save(reports.filter((r) => r !== report))
    return new HttpResponse(null, { status: 204 })
  }),
]
