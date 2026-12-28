import { http, HttpResponse } from 'msw'
import type { FileIssue, ImportJob, ImportOffer, ImportRequest, ImportSource } from '../api/types'
import { currentUser, fail, unauthorized } from './handlers'
import { addImportedMatch } from './matches'

/**
 * Stand-in for the import API (backend/docs/import-api.md). All matches of the lists are invented. A job goes one step
 * further each time the list of jobs is read, and its match has the same sample events whatever was imported.
 */

const STORAGE_KEY = 'tacticlens.mock-imports'
const MAX_BYTES = 50 * 1024 * 1024
const COLUMNS = ['type', 'period', 'seconds', 'team', 'player', 'x', 'y']
const TYPES = ['pass', 'shot', 'carry', 'dribble', 'tackle', 'interception', 'foul', 'substitution', 'other']
const EXAMPLE = ['pass', 1, 0, 'Home FC', 'Player 10', 52.5, 34]

interface StoredJob extends ImportJob {
  source_match_id: string
  match_date: string
  season_label: string
}

type OfferRow = [id: string, competition: string, season: string, date: string, home: string, away: string]

const toOffer = ([id, competition, season, match_date, home_team, away_team]: OfferRow): ImportOffer => ({
  source_match_id: id,
  competition,
  season,
  match_date,
  home_team,
  away_team,
  home_score: 2,
  away_score: 1,
  match_id: null,
})

const withoutDate = (offer: ImportOffer): ImportOffer => ({
  ...offer,
  season: null,
  match_date: null,
  home_score: null,
  away_score: null,
})

const OFFERS: Record<ImportSource, ImportOffer[]> = {
  statsbomb: [
    toOffer(['sample-sb-4', 'Sample Cup', '2025', '2025-07-27', 'Northland', 'Eastland']),
    toOffer(['sample-sb-3', 'Sample Cup', '2025', '2025-07-23', 'Eastland', 'Westland']),
    toOffer(['sample-sb-2', 'Sample Cup', '2025', '2025-07-22', 'Northland', 'Southland']),
    toOffer(['sample-sb-1', 'Sample League', '2024/2025', '2025-04-12', 'Harbour City', 'Atlético Lago']),
  ],
  metrica: [
    withoutDate(toOffer(['sample-me-1', 'Sample game 1', '', '', 'Home', 'Away'])),
    withoutDate(toOffer(['sample-me-2', 'Sample game 2', '', '', 'Home', 'Away'])),
  ],
  idsse: [toOffer(['sample-id-1', 'Sample Second League', '2022/2023', '2023-05-27', 'FC Beispiel', 'SV Muster'])],
}

function seedJob(id: string, title: string, change: Partial<StoredJob>): StoredJob {
  return {
    job_id: id,
    team_id: 'team-itu',
    season_id: 'season-2026',
    season_label: '2026/27',
    source: 'upload',
    source_match_id: id,
    match_date: '2026-12-06',
    title,
    status: 'succeeded',
    attempts: 1,
    max_attempts: 3,
    error_message: null,
    match_id: null,
    requested_by: 'Murat Kaya',
    created_at: '2026-12-07T08:12:00Z',
    updated_at: '2026-12-07T08:14:00Z',
    can_retry: false,
    ...change,
  }
}

const createSeed = () => [
  seedJob('job-failed', 'FC Beispiel - SV Muster', {
    source: 'idsse',
    source_match_id: 'sample-id-1',
    match_date: '2023-05-27',
    status: 'failed',
    attempts: 3,
    error_message: 'The data source could not be reached.',
    requested_by: 'Selin Ateş',
    can_retry: true,
  }),
  seedJob('job-kadikoy', 'ITU Football - Kadıköy United', { match_id: 'match-kadikoy' }),
]

function load(): StoredJob[] {
  const stored = localStorage.getItem(STORAGE_KEY)
  return stored ? (JSON.parse(stored) as StoredJob[]) : createSeed()
}

const save = (jobs: StoredJob[]) => localStorage.setItem(STORAGE_KEY, JSON.stringify(jobs))

const matchIdOf = ({ job_id }: StoredJob) => `match-${job_id}`

function addMatch(job: StoredJob) {
  const [home_team, away_team] = job.title.split(' - ')
  const { team_id, season_id, season_label, match_date } = job
  addImportedMatch({ match_id: matchIdOf(job), team_id, season_id, season_label, match_date, home_team, away_team })
}

// The matches of finished imports are lost when the page is reloaded, the jobs are not.
for (const job of load()) if (job.match_id === matchIdOf(job)) addMatch(job)

function nextStep(job: StoredJob): StoredJob {
  const updated_at = new Date().toISOString()
  if (job.status === 'queued') return { ...job, status: 'running', attempts: job.attempts + 1, updated_at }
  if (job.status !== 'running') return job
  addMatch(job)
  return { ...job, status: 'succeeded', error_message: null, match_id: matchIdOf(job), updated_at }
}

const toJob = ({ source_match_id: _id, match_date: _date, season_label: _season, ...job }: StoredJob): ImportJob => job

/** The user and the season, or the error for somebody who may not import into this team. */
export function checkTeam(request: Request, teamId: unknown, seasonId?: unknown) {
  const user = currentUser(request)
  if (!user) return { error: unauthorized() }
  const membership = user.memberships.find((m) => m.team_id === teamId)
  if (!membership) return { error: fail(404, 'team_not_found', 'This team does not exist.') }
  if (membership.role === 'player') {
    return { error: fail(403, 'forbidden', 'Your role does not include this action.') }
  }
  const season = membership.seasons.find((s) => s.season_id === seasonId)
  if (seasonId !== undefined && !season) {
    return { error: fail(404, 'season_not_found', 'The team has no such season.', 'season_id') }
  }
  return { user, season_label: season?.label ?? '' }
}

type NewJob = Pick<StoredJob, 'team_id' | 'season_id' | 'season_label' | 'source' | 'source_match_id' | 'title' | 'match_date'>

function createJob(values: NewJob, requested_by: string) {
  const jobs = load()
  const same = jobs.filter((j) => j.team_id === values.team_id && j.source_match_id === values.source_match_id)
  const match_id = same.find((j) => j.match_id)?.match_id
  if (match_id) {
    const body = { code: 'match_exists', message: 'This match is in your library already.', match_id }
    return HttpResponse.json(body, { status: 409 })
  }
  if (same.some((j) => j.status === 'queued' || j.status === 'running')) {
    return fail(409, 'import_running', 'This match is being imported already.')
  }
  const now = new Date().toISOString()
  const job: StoredJob = {
    ...values,
    job_id: crypto.randomUUID(),
    status: 'queued',
    attempts: 0,
    max_attempts: 3,
    error_message: null,
    match_id: null,
    requested_by,
    created_at: now,
    updated_at: now,
    can_retry: false,
  }
  save([job, ...jobs])
  return HttpResponse.json(toJob(job), { status: 202 })
}

/** A few of the rules of the real validation, enough to show a rejected file. */
export function checkFile(text: string, isCsv: boolean, teams: string[]): FileIssue[] {
  const problem = (row: number | null, field: string | null, message: string) => ({ row, field, message })
  if (!text.trim()) return [problem(null, null, 'the file is empty')]
  let rows: { number: number; values: Record<string, unknown> }[]
  if (isCsv) {
    const [header, ...lines] = text.trim().split(/\r?\n/).map((line) => line.split(','))
    const missing = COLUMNS.filter((name) => !header.includes(name))
    if (missing.length > 0) return missing.map((name) => problem(1, name, 'required column is missing'))
    rows = lines.map((cells, index) => ({
      number: index + 2,
      values: Object.fromEntries(header.map((name, column) => [name, cells[column] ?? ''])),
    }))
  } else {
    try {
      const { events } = JSON.parse(text) as { events: Record<string, unknown>[] }
      rows = events.map((values, index) => ({ number: index + 1, values }))
    } catch {
      return [problem(1, null, 'not valid JSON')]
    }
  }
  return rows.flatMap(({ number, values: { type, team, x } }) => [
    ...(TYPES.includes(String(type))
      ? []
      : [problem(number, 'type', `'${type}' is not allowed; use one of: ${TYPES.join(', ')}`)]),
    ...(teams.includes(String(team))
      ? []
      : [problem(number, 'team', `'${team}' is not a team of this match: ${teams.join(', ')}`)]),
    ...(Number(x) >= 0 && Number(x) <= 105 ? [] : [problem(number, 'x', `${x} is outside 0 to 105`)]),
  ])
}

export const plain = (text: string) => text.toLowerCase().normalize('NFKD').replaceAll(/\p{M}/gu, '')

export const importHandlers = [
  http.get('*/api/import-sources/:source/matches', ({ request, params }) => {
    const query = new URL(request.url).searchParams
    const teamId = query.get('team_id')
    const { error } = checkTeam(request, teamId)
    if (error) return error
    const words = plain(query.get('search') ?? '').split(/\s+/)
    const jobs = load().filter((job) => job.team_id === teamId && job.match_id)
    const matches = OFFERS[params.source as ImportSource]
      .filter(({ competition, season, match_date, home_team, away_team }) => {
        const text = plain([competition, season, match_date, home_team, away_team].join(' '))
        return words.every((word) => text.includes(word))
      })
      .map((offer) => ({
        ...offer,
        match_id: jobs.find((job) => job.source_match_id === offer.source_match_id)?.match_id ?? null,
      }))
    const attribution = 'Sample list of the mock API: these matches are invented and not data of the source.'
    return HttpResponse.json({ attribution, total: matches.length, matches })
  }),

  http.get('*/api/imports/template.:ending', ({ params }) => {
    const isCsv = params.ending === 'csv'
    const event = Object.fromEntries(COLUMNS.map((name, index) => [name, EXAMPLE[index]]))
    const text = isCsv ? `${COLUMNS.join()}\n${EXAMPLE.join()}\n` : JSON.stringify({ events: [event] }, null, 2)
    return new HttpResponse(text, {
      headers: {
        'Content-Type': isCsv ? 'text/csv' : 'application/json',
        'Content-Disposition': `attachment; filename="sample-template.${isCsv ? 'csv' : 'json'}"`,
      },
    })
  }),

  http.get('*/api/imports', ({ request }) => {
    const teamId = new URL(request.url).searchParams.get('team_id')
    const { error } = checkTeam(request, teamId)
    if (error) return error
    const jobs = load()
    save(jobs.map((job) => (job.team_id === teamId ? nextStep(job) : job)))
    return HttpResponse.json(jobs.filter((job) => job.team_id === teamId).map(toJob))
  }),

  http.post('*/api/imports', async ({ request }) => {
    const { team_id, season_id, source, source_match_id, match_date } = (await request.clone().json()) as ImportRequest
    const { user, season_label, error } = checkTeam(request, team_id, season_id)
    if (error) return error
    const offer = OFFERS[source].find((o) => o.source_match_id === source_match_id)
    if (!offer) return fail(404, 'source_match_not_found', 'The source has no such match.', 'source_match_id')
    const date = offer.match_date ?? match_date
    if (!date) {
      return fail(422, 'invalid_input', 'This source has no date for the match. Enter the date.', 'match_date')
    }
    const title = `${offer.home_team} - ${offer.away_team}`
    return createJob({ team_id, season_id, season_label, source, source_match_id, title, match_date: date }, user.name)
  }),

  http.post('*/api/imports/upload', async ({ request }) => {
    const form = await request.clone().formData()
    const value = (name: string) => String(form.get(name) ?? '').trim()
    const [team_id, season_id, match_date] = [value('team_id'), value('season_id'), value('match_date')]
    const teams = [value('home_team'), value('away_team')]
    const { user, season_label, error } = checkTeam(request, team_id, season_id)
    if (error) return error
    const file = form.get('file') as File
    if (file.size > MAX_BYTES) {
      return fail(413, 'file_too_large', 'The file is too large. CSV and JSON files of at most 50 MB are accepted.', 'file')
    }
    const text = await file.text()
    const issues = checkFile(text, file.name.toLowerCase().endsWith('.csv'), teams)
    if (issues.length > 0) {
      const problems = issues.length === 1 ? '1 problem' : `${issues.length} problems`
      const message = `The file has ${problems}. Nothing was imported.`
      return HttpResponse.json({ code: 'invalid_file', message, field: 'file', issues: issues.slice(0, 100) }, { status: 422 })
    }
    const title = teams.join(' - ')
    // The same file for the same match is the same match.
    const source_match_id = `${title}/${match_date}/${text.length}`
    return createJob({ team_id, season_id, season_label, source: 'upload', source_match_id, title, match_date }, user.name)
  }),

  http.post('*/api/imports/:jobId/retry', ({ request, params }) => {
    const jobs = load()
    const job = jobs.find((j) => j.job_id === params.jobId)
    if (!job) return fail(404, 'job_not_found', 'This import does not exist.')
    const { error } = checkTeam(request, job.team_id)
    if (error) return error
    if (!job.can_retry) return fail(409, 'not_retryable', 'Only a failed import can be started again.')
    Object.assign(job, { status: 'queued', attempts: 0, error_message: null, can_retry: false })
    save(jobs)
    return HttpResponse.json(toJob(job), { status: 202 })
  }),
]
