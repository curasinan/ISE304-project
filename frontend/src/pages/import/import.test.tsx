import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { AxiosError, type AxiosResponse } from 'axios'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../api/client'
import type { ApiErrorBody, ImportJob, ImportOffer } from '../../api/types'
import { checkFile } from '../../mocks/imports'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'

const HEADER = 'type,period,seconds,team,player,x,y'

const JOB: ImportJob = {
  job_id: 'job-1',
  team_id: 'team-itu',
  season_id: 'season-2026',
  source: 'statsbomb',
  title: 'Northland - Eastland',
  status: 'queued',
  attempts: 0,
  max_attempts: 3,
  error_message: null,
  match_id: null,
  requested_by: 'Murat Kaya',
  created_at: '2026-12-28T10:15:00Z',
  updated_at: '2026-12-28T10:15:02Z',
  can_retry: false,
}

const serveJobs = (...jobs: Partial<ImportJob>[]) =>
  server.use(
    http.get('*/api/imports', () => HttpResponse.json(jobs.map((job, index) => ({ ...JOB, job_id: `job-${index}`, ...job })))),
  )

async function openImport(as = 'user-murat') {
  const user = renderApp('/import', { as })
  await screen.findByRole('list', { name: 'Matches' })
  return user
}

const offers = () => within(screen.getByRole('list', { name: 'Matches' }))
const jobs = () => within(screen.getByRole('list', { name: 'Import jobs' }))
const startButton = () => screen.getByRole('button', { name: 'Start import' })
const card = (title: string) => within(screen.getByRole('heading', { name: title }).closest('section')!)

afterEach(() => vi.restoreAllMocks())

describe('import from an open dataset (UC-04, FR-06)', () => {
  it('imports the selected match into the chosen season', async () => {
    let sent: unknown
    server.use(
      http.post('*/api/imports', async ({ request }) => {
        sent = await request.json()
        return HttpResponse.json(JOB, { status: 202 })
      }),
    )
    const user = await openImport()
    expect(startButton()).toBeDisabled()
    await user.click(offers().getByRole('button', { name: /Northland – Eastland/ }))
    expect(offers().getByRole('button', { pressed: true })).toHaveTextContent('Sample Cup · 2025 · 2025-07-27 · 2 – 1')
    await user.selectOptions(card('From an open dataset').getByLabelText('Season in your library'), '2025/26')
    await user.click(startButton())
    expect(await screen.findByText(/The import of Northland - Eastland was started/)).toBeInTheDocument()
    expect(sent).toEqual({
      team_id: 'team-itu',
      season_id: 'season-2025',
      source: 'statsbomb',
      source_match_id: 'sample-sb-4',
    })
    expect(startButton()).toBeDisabled()
  })

  it('follows the job until the match can be opened', async () => {
    const user = await openImport()
    await user.click(offers().getByRole('button', { name: /Northland – Southland/ }))
    await user.click(startButton())
    expect(await jobs().findByText('Northland - Southland')).toBeInTheDocument()
    expect(jobs().getByText('Waiting for a free worker')).toBeInTheDocument()
    expect(await jobs().findByText('Attempt 1 of 3', {}, { timeout: 3500 })).toBeInTheDocument()
    expect(jobs().getByRole('progressbar', { name: 'Import of Northland - Southland' })).toBeInTheDocument()
    const link = await jobs().findByRole('link', { name: 'Open match: Northland - Southland' }, { timeout: 3500 })
    // The list of the source knows it now too.
    expect(await offers().findByText('In your library')).toBeInTheDocument()
    await user.click(link)
    expect(await screen.findByRole('table', { name: 'Team metrics' })).toBeInTheDocument()
    expect(screen.getByText('Sample data')).toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Matches' }))
    expect(await screen.findByRole('link', { name: /Northland.*Southland/ })).toBeInTheDocument()
  }, 10_000)

  it('searches after the typing stops', async () => {
    const searches: (string | null)[] = []
    server.events.on('request:start', ({ request }) => {
      const url = new URL(request.url)
      if (url.pathname.includes('/import-sources/')) searches.push(url.searchParams.get('search'))
    })
    const user = await openImport()
    await user.type(screen.getByLabelText('Search competition, team or date'), 'atletico 2025')
    await waitFor(() => expect(offers().getAllByRole('listitem')).toHaveLength(1))
    expect(offers().getByText('Harbour City – Atlético Lago')).toBeInTheDocument()
    expect(searches.at(-1)).toBe('atletico 2025')
    expect(searches.length).toBeLessThan(5)
    await user.type(screen.getByLabelText('Search competition, team or date'), ' xyz')
    expect(await screen.findByText('No match was found.')).toBeInTheDocument()
    server.events.removeAllListeners()
  })

  it('asks for the date when the source has none', async () => {
    let sent: unknown
    server.use(
      http.post('*/api/imports', async ({ request }) => {
        sent = await request.json()
        return HttpResponse.json(JOB, { status: 202 })
      }),
    )
    const user = await openImport()
    await user.click(screen.getByRole('radio', { name: 'Metrica' }))
    await user.click((await offers().findAllByRole('button', { name: /Home – Away/ }))[0])
    await user.click(startButton())
    expect(sent).toBeUndefined()
    fireEvent.change(screen.getByLabelText('Date of the match'), { target: { value: '2026-12-01' } })
    await user.click(startButton())
    await waitFor(() => expect(sent).toMatchObject({ source: 'metrica', match_date: '2026-12-01' }))
  })

  it('says how many matches are not in the list and shows the attribution (NFR-17)', async () => {
    const offer: ImportOffer = {
      source_match_id: '1',
      competition: 'Cup',
      season: null,
      match_date: '2026-01-01',
      home_team: 'A',
      away_team: 'B',
      home_score: null,
      away_score: null,
      match_id: null,
    }
    server.use(
      http.get('*/api/import-sources/:source/matches', () =>
        HttpResponse.json({ attribution: 'Data by the source.', total: 120, matches: [offer] }),
      ),
    )
    await openImport()
    expect(screen.getByText(/The newest 1 of 120 matches/)).toBeInTheDocument()
    expect(screen.getByText('Data by the source.')).toBeInTheDocument()
  })

  it('offers to try again when the source cannot be reached (UC-04 E1)', async () => {
    server.use(
      http.get(
        '*/api/import-sources/:source/matches',
        () => HttpResponse.json({ code: 'source_unavailable', message: 'The data source cannot be reached.' }, { status: 502 }),
        { once: true },
      ),
    )
    const user = renderApp('/import', { as: 'user-murat' })
    expect(await screen.findByText(/The data source cannot be reached/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('list', { name: 'Matches' })).toBeInTheDocument()
  })

  it('offers to open a match that is in the library already (UC-04 A1)', async () => {
    server.use(
      http.post('*/api/imports', () =>
        HttpResponse.json(
          { code: 'match_exists', message: 'This match is in your library already.', match_id: 'match-kadikoy' },
          { status: 409 },
        ),
      ),
    )
    const user = await openImport()
    await user.click(offers().getByRole('button', { name: /Northland – Eastland/ }))
    await user.click(startButton())
    await screen.findByText(/in your library already/)
    expect(screen.getByRole('link', { name: 'Open match' })).toHaveAttribute('href', '/matches/match-kadikoy')
  })

  it('says why the import was not started', async () => {
    server.use(
      http.post('*/api/imports', () =>
        HttpResponse.json({ code: 'queue_unavailable', message: 'The import cannot be started.' }, { status: 503 }),
      ),
    )
    const user = await openImport()
    await user.click(offers().getByRole('button', { name: /Northland – Eastland/ }))
    await user.click(startButton())
    expect(await screen.findByRole('alert')).toHaveTextContent('The import cannot be started.')
  })
})

describe('upload of a file (UC-05, FR-07)', () => {
  const upload = () => card('Upload your own file')

  const file = new File([HEADER], 'itu_kadikoy.csv')

  // jsdom cannot send a form with a file to the mock API, so the answers are given here.
  const accept = () => vi.spyOn(api, 'postForm').mockResolvedValue({ data: { ...JOB, title: 'ITU Football - Kadıköy United' } })
  const reject = (data: ApiErrorBody) =>
    vi
      .spyOn(api, 'postForm')
      .mockRejectedValueOnce(new AxiosError('', '', undefined, undefined, { data, status: 422 } as AxiosResponse))

  async function fillIn(user: Awaited<ReturnType<typeof openImport>>) {
    await user.upload(upload().getByLabelText('Match file'), file)
    await user.type(upload().getByLabelText('Home team'), 'ITU Football')
    await user.type(upload().getByLabelText('Away team'), 'Kadıköy United')
    fireEvent.change(upload().getByLabelText('Date'), { target: { value: '2026-12-20' } })
  }

  it('sends the file with the data of the match', async () => {
    const postForm = accept()
    const user = await openImport()
    await fillIn(user)
    expect(upload().getByText('itu_kadikoy.csv')).toBeInTheDocument()
    await user.click(upload().getByRole('button', { name: 'Upload file' }))
    expect(await screen.findByText(/The import of ITU Football - Kadıköy United was started/)).toBeInTheDocument()
    expect(postForm).toHaveBeenCalledWith('/imports/upload', {
      team_id: 'team-itu',
      season_id: 'season-2026',
      home_team: 'ITU Football',
      away_team: 'Kadıköy United',
      match_date: '2026-12-20',
      file,
    })
    expect(upload().getByLabelText('Home team')).toHaveValue('')
    expect(upload().getByText(/Drop a CSV or JSON file here/)).toBeInTheDocument()
  })

  it('lists the problems of a rejected file and accepts the corrected one', async () => {
    reject({
      code: 'invalid_file',
      message: 'The file has 2 problems. Nothing was imported.',
      field: 'file',
      issues: [
        { row: 2, field: 'type', message: "'pas' is not allowed; use one of: pass, shot" },
        { row: 3, field: 'x', message: '130 is outside 0 to 105' },
      ],
    })
    const user = await openImport()
    await fillIn(user)
    await user.click(upload().getByRole('button', { name: 'Upload file' }))
    const table = await upload().findByRole('table', { name: 'Problems of the file' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent(/^2type'pas' is not allowed/)
    expect(rows[1]).toHaveTextContent('3x130 is outside 0 to 105')
    expect(upload().getByRole('alert')).toHaveTextContent('itu_kadikoy.csv was rejected. The file has 2 problems.')
    accept()
    await user.upload(upload().getByLabelText('Match file'), file)
    expect(upload().queryByRole('table')).not.toBeInTheDocument()
    await user.click(upload().getByRole('button', { name: 'Upload file' }))
    expect(await screen.findByText(/was started/)).toBeInTheDocument()
  })

  it('shows a problem of the whole file without a row', async () => {
    const message = 'The file has 1 problem. Nothing was imported.'
    reject({ code: 'invalid_file', message, issues: [{ row: null, field: null, message: 'the file is empty' }] })
    const user = await openImport()
    await fillIn(user)
    await user.click(upload().getByRole('button', { name: 'Upload file' }))
    expect(await upload().findByRole('row', { name: '– – the file is empty' })).toBeInTheDocument()
  })

  it('says when the server refuses the upload for another reason', async () => {
    reject({ code: 'import_running', message: 'This match is being imported already.' })
    const user = await openImport()
    await fillIn(user)
    await user.click(upload().getByRole('button', { name: 'Upload file' }))
    expect(await upload().findByRole('alert')).toHaveTextContent('This match is being imported already.')
  })

  it('refuses a wrong type and a file over 50 MB before the upload (UC-05 E1)', async () => {
    const user = await openImport()
    const drop = (file: File) =>
      fireEvent.drop(upload().getByText(/Drop a CSV|Choose another file/).closest('label')!, {
        dataTransfer: { files: [file] },
      })
    drop(new File(['x'], 'match.xlsx'))
    expect(upload().getByText('match.xlsx is not a CSV or JSON file.')).toBeInTheDocument()
    const large = new File(['x'], 'match.json')
    Object.defineProperty(large, 'size', { value: 50 * 1024 * 1024 + 1 })
    drop(large)
    expect(upload().getByText('match.json is larger than 50 MB.')).toBeInTheDocument()
    await user.click(upload().getByRole('button', { name: 'Upload file' }))
    expect(screen.queryByText(/was started/)).not.toBeInTheDocument()
  })

  it('names the missing values', async () => {
    const user = await openImport()
    await user.click(upload().getByRole('button', { name: 'Upload file' }))
    for (const text of ['Choose a file.', 'Enter the home team.', 'Enter the away team.', 'Enter the date.']) {
      expect(upload().getByText(text)).toBeInTheDocument()
    }
    await user.type(upload().getByLabelText('Home team'), 'ITU')
    await user.type(upload().getByLabelText('Away team'), 'ITU')
    expect(upload().getByText('Enter two different teams.')).toBeInTheDocument()
  })

  it('downloads the template', async () => {
    let name = ''
    URL.createObjectURL = vi.fn(() => 'blob:template')
    URL.revokeObjectURL = vi.fn()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      name = this.download
    })
    const user = await openImport()
    await user.click(upload().getByRole('button', { name: 'Download CSV' }))
    await waitFor(() => expect(name).toBe('sample-template.csv'))
    server.use(http.get('*/api/imports/template.json', () => new HttpResponse(null, { status: 500 })))
    await user.click(upload().getByRole('button', { name: 'Download JSON' }))
    expect(await upload().findByRole('alert')).toHaveTextContent('Something went wrong')
  })
})

describe('import jobs (FR-08)', () => {
  it('explains every status', async () => {
    serveJobs(
      { title: 'A - B', error_message: 'The data source could not be reached.', attempts: 1 },
      { title: 'C - D', status: 'running', attempts: 2 },
      { title: 'E - F', status: 'succeeded', match_id: 'match-kadikoy', source: 'upload' },
      { title: 'G - H', status: 'succeeded', requested_by: null },
      { title: 'I - J', status: 'failed', error_message: 'The import took too long.', can_retry: true },
    )
    await openImport()
    const [queued, running, succeeded, deleted, failed] = await jobs().findAllByRole('listitem')
    expect(queued).toHaveTextContent('Trying again soon: The data source could not be reached.')
    expect(running).toHaveTextContent('Attempt 2 of 3')
    expect(succeeded).toHaveTextContent('Uploaded file · Murat Kaya')
    expect(within(succeeded).getByRole('link', { name: 'Open match: E - F' })).toHaveAttribute(
      'href',
      '/matches/match-kadikoy',
    )
    expect(deleted).toHaveTextContent('The match was deleted.')
    expect(failed).toHaveTextContent('The import took too long.')
    expect(within(failed).getByRole('button', { name: 'Retry import: I - J' })).toBeInTheDocument()
  })

  it('starts a failed import again', async () => {
    const user = await openImport('user-selin')
    await user.click(await screen.findByRole('button', { name: 'Retry import: FC Beispiel - SV Muster' }))
    expect(await jobs().findByText('Waiting for a free worker')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Retry import/ })).not.toBeInTheDocument()
  })

  it('says why an import cannot be started again', async () => {
    server.use(
      http.post('*/api/imports/:id/retry', () =>
        HttpResponse.json({ code: 'queue_unavailable', message: 'Please try again later.' }, { status: 503 }),
      ),
    )
    const user = await openImport()
    await user.click(await screen.findByRole('button', { name: /Retry import/ }))
    expect(await jobs().findByRole('alert')).toHaveTextContent('Please try again later.')
  })

  it('says when there is no import yet, and loads again after an error', async () => {
    server.use(http.get('*/api/imports', () => new HttpResponse(null, { status: 500 }), { once: true }))
    const user = await openImport()
    serveJobs()
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Nothing was imported yet.')).toBeInTheDocument()
  })
})

describe('the way to the page', () => {
  it('leads there from an empty season, but not for a player', async () => {
    server.use(http.get('*/api/matches', () => HttpResponse.json([])))
    renderApp('/matches', { as: 'user-selin' })
    expect(await screen.findByRole('link', { name: 'Import a match' })).toHaveAttribute('href', '/import')
  })

  it('does not offer it to a player', async () => {
    server.use(http.get('*/api/matches', () => HttpResponse.json([])))
    renderApp('/matches', { as: 'user-can' })
    await screen.findByText(/no matches in this season/)
    await act(async () => {})
    expect(screen.queryByRole('link', { name: 'Import a match' })).not.toBeInTheDocument()
  })
})

describe('sample validation', () => {
  it.each([
    [HEADER.replace('type,', ''), true, [[1, 'type']]],
    ['{', false, [[1, null]]],
    [JSON.stringify({ events: [{ type: 'pass', team: 'A', x: 3 }] }), false, []],
    [`${HEADER}\nshot,1,0,C,Player,3,3`, true, [[2, 'team']]],
    [`${HEADER}\npas,1,0,A,Player,130,3`, true, [[2, 'type'], [2, 'x']]],
    [' ', true, [[null, null]]],
  ])('checks %s', (text, isCsv, places) => {
    expect(checkFile(text, isCsv, ['A', 'B']).map(({ row, field }) => [row, field])).toEqual(places)
  })
})
