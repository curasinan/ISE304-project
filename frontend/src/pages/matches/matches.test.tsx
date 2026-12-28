import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { MATCHES } from '../../mocks/matches'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'

const SHOTS = '/matches/match-kadikoy/shots'
const HEATMAPS = '/matches/match-kadikoy/heatmaps'

const markers = () => within(screen.getByRole('group', { name: 'Shot map' })).queryAllByRole('button')
const totals = (row: string) =>
  within(screen.getByRole('row', { name: new RegExp(`^${row}`) }))
    .getAllByRole('cell')
    .map((cell) => cell.textContent)

async function openShots(path = SHOTS) {
  const user = renderApp(path, { as: 'user-murat' })
  await screen.findByRole('group', { name: 'Shot map' })
  return user
}

describe('match list', () => {
  it('opens the overview of a match and marks sample data', async () => {
    const user = renderApp('/matches', { as: 'user-murat' })
    await user.click(await screen.findByRole('link', { name: /Kadıköy United/ }))
    expect(await screen.findByRole('table', { name: 'Team metrics' })).toBeInTheDocument()
    expect(screen.getByText('Sample data')).toBeInTheDocument()
    expect(screen.getByText('Replay (no tracking data)')).toBeInTheDocument()
  })

  it('shows the matches of the chosen season', async () => {
    const user = renderApp('/matches', { as: 'user-murat' })
    await user.selectOptions(await screen.findByLabelText('Team and season'), 'ITU Football · 2025/26')
    expect(await screen.findByRole('link', { name: /Galata Rovers/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Kadıköy United/ })).not.toBeInTheDocument()
  })

  it('says when a season has no matches', async () => {
    server.use(http.get('*/api/matches', () => HttpResponse.json([])))
    renderApp('/matches', { as: 'user-murat' })
    expect(await screen.findByText(/no matches in this season/)).toBeInTheDocument()
  })

  it('loads again after an error', async () => {
    server.use(http.get('*/api/matches', () => new HttpResponse(null, { status: 500 }), { once: true }))
    const user = renderApp('/matches', { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: /Kadıköy United/ })).toBeInTheDocument()
  })
})

describe('match access', () => {
  it('shows a player only the overview', async () => {
    renderApp('/matches/match-kadikoy', { as: 'user-can' })
    expect(await screen.findByRole('heading', { name: 'Your summary' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Shots & xG' })).not.toBeInTheDocument()
  })

  it('refuses a player the shot map', async () => {
    renderApp(SHOTS, { as: 'user-can' })
    expect(await screen.findByRole('heading', { name: /do not have access/ })).toBeInTheDocument()
  })

  it('reports an unknown match', async () => {
    renderApp('/matches/unknown', { as: 'user-murat' })
    expect(await screen.findByText(/This match does not exist/)).toBeInTheDocument()
  })
})

describe('shot map with xG (UC-08, FR-18, FR-19)', () => {
  it('draws one marker per shot with the xG value of the API', async () => {
    await openShots()
    expect(markers()).toHaveLength(25)
    const map = screen.getByRole('group', { name: 'Shot map' })
    const labels = [...map.querySelectorAll('text')].map((text) => text.textContent)
    expect(labels.sort()).toEqual(MATCHES[0].shots.map((shot) => shot.xg?.toFixed(2)).sort())
  })

  it('makes the marker larger for a higher xG', async () => {
    await openShots()
    const radius = (name: RegExp) => Number(screen.getByRole('button', { name }).getAttribute('r'))
    expect(radius(/xG 0\.48/)).toBeGreaterThan(radius(/xG 0\.31 · goal/))
    expect(radius(/xG 0\.31 · goal/)).toBeGreaterThan(radius(/xG 0\.04/))
  })

  it('shows the totals of both teams', async () => {
    await openShots()
    expect(totals('Full match')).toEqual(['1.62', '2.48'])
    expect(totals('1st half')).toEqual(['0.76', '0.38'])
    expect(totals('2nd half')).toEqual(['0.86', '2.10'])
    expect(totals('Shots')).toEqual(['14 (6)', '11 (4)'])
    expect(totals('Goals')).toEqual(['2', '1'])
  })

  it('shows the details of the selected shot', async () => {
    const user = await openShots()
    expect(screen.queryByTestId('selected-shot')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^63'/ }))
    expect(
      screen.getByText("63' Kadıköy United · Efe Gür · right foot · open play · xG 0.48 · goal"),
    ).toBeInTheDocument()
    expect(screen.getByTestId('selected-shot')).toBeInTheDocument()
  })

  it('updates the map and the totals with the filters', async () => {
    const user = await openShots()
    await user.selectOptions(screen.getByLabelText('Period'), '2nd half')
    expect(markers()).toHaveLength(15)
    expect(totals('2nd half')).toEqual(['0.86', '2.10'])
    expect(totals('Shots')).toEqual(['7 (3)', '8 (3)'])

    await user.selectOptions(screen.getByLabelText('Team'), 'Kadıköy United')
    expect(markers()).toHaveLength(8)
    expect(totals('2nd half')).toEqual(['–', '2.10'])
  })

  it('filters by player, shows their heatmap and forgets them when the other team is chosen', async () => {
    const user = await openShots()
    await user.selectOptions(screen.getByLabelText('Player'), 'Efe Gür (ST)')
    expect(markers()).toHaveLength(3)
    expect(screen.getByLabelText('Heatmap player')).toHaveDisplayValue('Efe Gür (ST)')

    await user.selectOptions(screen.getByLabelText('Team'), 'ITU Football')
    expect(screen.getByLabelText('Player')).toHaveDisplayValue('All players')
    expect(markers()).toHaveLength(14)
  })

  it('shows an empty pitch when no shot fits the filter (A1)', async () => {
    const user = await openShots()
    await user.selectOptions(screen.getByLabelText('Player'), 'Emre Şahin (GK)')
    expect(markers()).toHaveLength(0)
    expect(screen.getByText('No shots for this filter')).toBeInTheDocument()
  })

  it('draws equal markers and a notice while the xG is missing (E1)', async () => {
    await openShots('/matches/match-moda/shots')
    expect(screen.getByText(/xG values are being computed/)).toBeInTheDocument()
    expect(new Set(markers().map((marker) => marker.getAttribute('r'))).size).toBe(1)
    expect(totals('Full match')).toEqual(['–', '–'])
  })

  it('shows an error of the API', async () => {
    server.use(http.get('*/api/matches/:id/shots', () => new HttpResponse(null, { status: 500 })))
    renderApp(SHOTS, { as: 'user-murat' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong')
  })
})

describe('heatmaps (FR-18)', () => {
  it('shows the heatmap of a player next to the shot map', async () => {
    const user = await openShots()
    expect(await screen.findByText(/All actions of Can Aydın \(LB\), 112 events/)).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Heatmap player'), 'Barış Güneş (ST)')
    expect(await screen.findByText(/All actions of Barış Güneş \(ST\), 49 events/)).toBeInTheDocument()
  })

  it('shows a team, a player and a period in full size', async () => {
    const user = renderApp(HEATMAPS, { as: 'user-selin' })
    expect(await screen.findByText(/All actions of ITU Football, 898 events/)).toBeInTheDocument()
    const map = screen.getByRole('group', { name: 'Heatmap of ITU Football' })
    expect(map.querySelectorAll('[filter] rect').length).toBeGreaterThan(0)

    await user.selectOptions(screen.getByLabelText('Player'), 'Can Aydın (LB)')
    await user.selectOptions(screen.getByLabelText('Period'), '1st half')
    expect(await screen.findByText(/Can Aydın \(LB\), 56 events/)).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Team'), 'Kadıköy United')
    expect(await screen.findByText(/All actions of Kadıköy United/)).toBeInTheDocument()
    expect(screen.getByLabelText('Player')).toHaveDisplayValue('Whole team')
  })

  it('says when there are no actions', async () => {
    server.use(http.get('*/api/matches/:id/heatmap', () => HttpResponse.json({ events: 0, counts: [[0, 0]] })))
    renderApp(HEATMAPS, { as: 'user-murat' })
    expect(await screen.findByText('No actions of ITU Football in this period.')).toBeInTheDocument()
  })

  it('loads the heatmap again after an error', async () => {
    server.use(
      http.get('*/api/matches/:id/heatmap', () => new HttpResponse(null, { status: 500 }), { once: true }),
    )
    const user = renderApp(HEATMAPS, { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(screen.getByText(/898 events/)).toBeInTheDocument())
  })
})
