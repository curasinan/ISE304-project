import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'
import { formatValues } from './reportText'

const list = () => within(screen.getByRole('heading', { name: /^(Generated|Shared) reports$/ }).closest('section')!)
const preview = () => within(screen.getByRole('article'))
const POST_MATCH = 'Post-match report: ITU Football 2-1 Kadıköy United'

async function open(as = 'user-murat', path = '/reports') {
  const user = renderApp(path, { as })
  await screen.findByRole('article')
  await screen.findByRole('heading', { name: /Summary/ })
  return user
}

afterEach(() => vi.restoreAllMocks())

describe('report preview (FR-28)', () => {
  it('shows the newest report with its four sections', async () => {
    await open()
    expect(preview().getByRole('heading', { name: POST_MATCH })).toBeInTheDocument()
    expect(preview().getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
      '1 · Summary',
      '2 · Key metrics',
      '3 · Shots and xG',
      '4 · Tactical observations',
    ])
    expect(preview().getByText('Expected goals (xG)').nextElementSibling).toHaveTextContent('1.62 – 2.48')
    expect(preview().getAllByRole('img', { name: /xG/ })).toHaveLength(25)
    expect(preview().getByRole('img', { name: 'Kadıköy United · xG 0.48 · goal' })).toBeInTheDocument()
    expect(preview().getByText(/Generated 2026-12-07 09:02 by Murat Kaya/)).toBeInTheDocument()
  })

  it('opens another report of the list', async () => {
    const user = await open()
    await user.click(list().getByRole('button', { name: /Moda Athletic/ }))
    expect(
      await screen.findByRole('heading', { name: 'Opponent scouting report: Moda Athletic' }),
    ).toBeInTheDocument()
    // The xG of this match is not computed yet.
    expect((await preview().findByText('Expected goals (xG)')).nextElementSibling).toHaveTextContent('n/a')
    expect(preview().getAllByRole('img', { name: 'Moda Athletic · xG not available · saved' })).toHaveLength(1)
    expect(list().getByRole('button', { name: /Moda Athletic/ })).toHaveAttribute('aria-current', 'true')
  })

  it('has no shot map when there are no shots', async () => {
    await open('user-murat')
    server.use(
      http.get('*/api/reports/report-moda', () =>
        HttpResponse.json({
          match_ids: ['a', 'b'],
          sections: {
            summary: ['Nothing happened.'],
            columns: ['Moda Athletic'],
            key_metrics: [],
            shots_and_xg: ['No shots.'],
            shots: [],
            tactical_observations: ['None.'],
          },
        }),
      ),
    )
    list().getByRole('button', { name: /Moda Athletic/ }).click()
    expect(await screen.findByText('No shots.')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Shot map' })).not.toBeInTheDocument()
    expect(screen.getByText(/· 2 matches/)).toBeInTheDocument()
  })

  it('marks a report about sample matches', async () => {
    await open()
    expect(await preview().findByText('Sample data')).toBeInTheDocument()
  })

  it('does not mark a report about real matches', async () => {
    server.use(http.get('*/api/matches/match-kadikoy', () => HttpResponse.json({ source: 'statsbomb' })))
    await open()
    expect(screen.queryByText('Sample data')).not.toBeInTheDocument()
  })

  it('writes the values of one or two teams', () => {
    expect(formatValues({ id: 'possession', name: '', unit: '%', values: [54, 46] })).toBe('54% – 46%')
    expect(formatValues({ id: 'xg', name: '', unit: '', values: [2.1] })).toBe('2.10')
    expect(formatValues({ id: 'ppda', name: '', unit: '', values: [null, 9.8] })).toBe('n/a – 9.8')
  })
})

describe('generating a report (UC-12)', () => {
  it('makes a post-match report and opens it', async () => {
    const user = await open()
    await user.selectOptions(screen.getByLabelText('Match'), 'Moda Athletic – ITU Football · 2026-11-22')
    await user.click(screen.getByRole('button', { name: 'Generate' }))
    expect(
      await screen.findByRole('heading', { name: 'Post-match report: Moda Athletic 0-1 ITU Football' }),
    ).toBeInTheDocument()
    expect(list().getAllByRole('button')).toHaveLength(3)
  })

  it('makes a scouting report and says how many matches it can use (FR-29)', async () => {
    const user = await open()
    await user.selectOptions(screen.getByLabelText('Report type'), 'Opponent scouting report')
    await user.selectOptions(await screen.findByLabelText('Opponent'), 'Kadıköy United (1 match in library)')
    await user.click(screen.getByRole('button', { name: 'Generate' }))
    expect(
      await screen.findByRole('heading', { name: 'Opponent scouting report: Kadıköy United' }),
    ).toBeInTheDocument()
    expect(await screen.findByText(/uses 1 match of Kadıköy United/)).toBeInTheDocument()
  })

  it('starts with the match from which the coach came', async () => {
    const user = renderApp('/matches/match-moda', { as: 'user-murat' })
    await user.click(await screen.findByRole('link', { name: 'Generate report' }))
    expect(await screen.findByLabelText('Match')).toHaveValue('match-moda')
  })

  it('shows an error and tries again (E1)', async () => {
    const user = await open()
    server.use(
      http.post('*/api/reports', () => HttpResponse.json({ code: 'x', message: 'The model is busy.' }, { status: 503 }), {
        once: true,
      }),
    )
    await user.click(screen.getByRole('button', { name: 'Generate' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The report could not be generated. The model is busy.')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(list().getAllByRole('button')).toHaveLength(3))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('asks for a match when the library is empty (A1)', async () => {
    server.use(
      http.get('*/api/reports', () => HttpResponse.json([])),
      http.get('*/api/matches', () => HttpResponse.json([])),
      http.get('*/api/teams/:id/opponents', () => HttpResponse.json([])),
    )
    const user = renderApp('/reports', { as: 'user-murat' })
    expect(await screen.findByText(/There are no matches in this season yet/)).toBeInTheDocument()
    expect(screen.getByText(/There are no reports yet/)).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Report type'), 'Opponent scouting report')
    expect(screen.getByText(/Import a match of the opponent first/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Generate' })).not.toBeInTheDocument()
  })
})

describe('PDF (FR-30)', () => {
  it('downloads the file with the name of the server', async () => {
    URL.createObjectURL = vi.fn(() => 'blob:report')
    let name = ''
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      name = this.download
    })
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'Download PDF' }))
    await waitFor(() => expect(name).toBe('sample-post-match-report.pdf'))
    expect(URL.createObjectURL).toHaveBeenCalledOnce()
  })

  it('keeps the report on the screen when the download fails (E2)', async () => {
    server.use(http.get('*/api/reports/:id/pdf', () => new HttpResponse(null, { status: 500 })))
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'Download PDF' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('The PDF could not be downloaded.')
    expect(preview().getByRole('heading', { name: /Summary/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Download PDF' })).toBeEnabled()
  })
})

describe('sharing and deleting (FR-31)', () => {
  it('shares a report with the players', async () => {
    const user = await open('user-murat', '/reports?report=report-moda')
    const button = () => within(list().getByRole('button', { name: /Moda Athletic/ }))
    expect(button().queryByText('Shared with players')).not.toBeInTheDocument()
    await user.click(screen.getByRole('switch', { name: /Shared with players/ }))
    expect(await button().findByText('Shared with players')).toBeInTheDocument()
    expect(screen.getByRole('switch')).toBeChecked()
  })

  it('says when the sharing could not be changed', async () => {
    server.use(http.patch('*/api/reports/:id', () => new HttpResponse(null, { status: 500 })))
    const user = await open()
    await user.click(screen.getByRole('switch'))
    expect(await screen.findByRole('alert')).toHaveTextContent('The sharing could not be changed.')
    expect(screen.getByRole('switch')).toBeChecked()
  })

  it('asks before it deletes a report', async () => {
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'Delete' }))
    expect(screen.getByText(/The players can no longer read it either/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(list().getAllByRole('button')).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: 'Delete' }))
    await user.click(screen.getByRole('button', { name: 'Delete report' }))
    await waitFor(() => expect(list().getAllByRole('button')).toHaveLength(1))
    expect(screen.getByRole('heading', { name: 'Opponent scouting report: Moda Athletic' })).toBeInTheDocument()
  })
})

describe('roles', () => {
  it('lets an analyst make scouting reports only, without sharing', async () => {
    await open('user-selin')
    expect(await screen.findByLabelText('Opponent')).toBeInTheDocument()
    expect(screen.queryByLabelText('Report type')).not.toBeInTheDocument()
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
    expect(list().getAllByRole('button')).toHaveLength(2)
  })

  it('shows a player the shared reports only', async () => {
    await open('user-can', '/reports?report=report-moda')
    expect(list().getAllByRole('button')).toHaveLength(1)
    expect(screen.getByRole('heading', { name: POST_MATCH })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Download PDF' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Generate' })).not.toBeInTheDocument()
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })

  it('tells a player when nothing is shared', async () => {
    server.use(http.get('*/api/reports', () => HttpResponse.json([])))
    renderApp('/reports', { as: 'user-can' })
    expect(await screen.findByText('The coach has not shared a report yet.')).toBeInTheDocument()
  })

  it.each(['user-selin', 'user-can'])('has no "Generate report" in a match for %s', async (as) => {
    renderApp('/matches/match-kadikoy', { as })
    expect(await screen.findByRole('navigation', { name: 'Match' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Generate report' })).not.toBeInTheDocument()
  })
})

it('loads the reports again after an error', async () => {
  server.use(http.get('*/api/reports', () => new HttpResponse(null, { status: 500 }), { once: true }))
  const user = renderApp('/reports', { as: 'user-murat' })
  await user.click(await screen.findByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('article')).toBeInTheDocument()
})
