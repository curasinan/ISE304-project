import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { db } from '../../mocks/db'
import { MATCHES } from '../../mocks/matches'
import { createMetrics } from '../../mocks/passes'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'
import { splitShare } from './metrics'
import { playerLabel } from './players'

const OVERVIEW = '/matches/match-kadikoy/overview'

const cells = (row: RegExp) =>
  within(screen.getByRole('row', { name: row }))
    .getAllByRole('cell')
    .map((cell) => cell.textContent)
const playerTable = () => screen.getByRole('table', { name: /^Player summary/ })
const playerRows = () => within(playerTable()).getAllByRole('row').slice(1)

async function openOverview(path = OVERVIEW, as = 'user-murat') {
  const user = renderApp(path, { as })
  await screen.findByRole('table', { name: /^Player summary/ })
  return user
}

describe('team metrics (UC-06, FR-10, FR-11, FR-16)', () => {
  it.each(['user-murat', 'user-selin'])('is the first tab of a match for %s', async (as) => {
    await openOverview('/matches/match-kadikoy', as)
    expect(screen.getByRole('link', { name: 'Overview' })).toHaveAttribute('aria-current', 'page')
  })

  it('shows the values of both teams', async () => {
    await openOverview()
    const table = screen.getByRole('table', { name: 'Team metrics' })
    expect(within(table).getAllByRole('rowheader').map((header) => header.textContent)).toEqual([
      'Possession',
      'Passing accuracy',
      'Progressive passes',
      'Shots',
      'Shots on target',
      'Goals',
      'xG',
      'PPDA',
      'Field tilt',
    ])
    expect(cells(/ Goals \d/)).toEqual(['2', '1'])
    expect(cells(/ xG /)).toEqual(['1.62', '2.48'])
    expect(cells(/ PPDA /)).toEqual(['9.8', '13.4'])
    expect(cells(/ Field tilt /)).toEqual(['57.3%', '42.7%'])
    expect(screen.getByText(/lower = more intensive pressing/)).toBeInTheDocument()
  })

  it('marks values that are not available', async () => {
    server.use(
      http.get('*/api/matches/:id/metrics', () =>
        HttpResponse.json({ teams: { home: { xg: null, shots: 3 }, away: { xg: 0.4, shots: 1 } }, players: {} }),
      ),
    )
    await openOverview()
    expect(cells(/ xG /)).toEqual(['–', '0.40'])
    expect(cells(/ PPDA /)).toEqual(['–', '–'])
  })

  it('loads again after an error', async () => {
    server.use(http.get('*/api/matches/:id/metrics', () => new HttpResponse(null, { status: 500 }), { once: true }))
    const user = renderApp(OVERVIEW, { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('table', { name: 'Team metrics' })).toBeInTheDocument()
  })

  it.each([
    [3, 1, 75],
    [0, 2, 0],
    [0, 0, null],
    [null, 2, null],
    [2, undefined, null],
  ])('splits the bar of %s and %s at %s percent', (home, away, share) => {
    expect(splitShare(home, away)).toBe(share)
  })
})

describe('player summary (UC-06, FR-12)', () => {
  it('shows eight players first and all of them on request', async () => {
    const user = await openOverview()
    expect(playerRows()).toHaveLength(8)
    await user.click(screen.getByRole('button', { name: 'Show all 11 players' }))
    expect(playerRows()).toHaveLength(11)
    // Barış Güneş has the shots of the 21st, 34th (goal) and 67th minute.
    const [number, position, minutes, , , shots, goals, xg] = cells(/Barış Güneş/)
    expect([number, position, minutes, shots, goals, xg]).toEqual(['9', 'ST', '90', '3', '1', '0.56'])
    await user.click(screen.getByRole('button', { name: 'Show fewer' }))
    expect(playerRows()).toHaveLength(8)
  })

  it('adds up to the values of the team', async () => {
    const user = await openOverview()
    await user.click(screen.getByRole('button', { name: /Show all/ }))
    const sum = (column: number) =>
      playerRows().reduce((total, row) => total + Number(within(row).getAllByRole('cell')[column].textContent), 0)
    expect(sum(4)).toBe(Number(cells(/ Progressive passes /)[0]))
    expect(sum(5)).toBe(14)
    expect(sum(6)).toBe(2)
  })

  it('switches to the other team', async () => {
    const user = await openOverview()
    await user.selectOptions(screen.getByLabelText('Team'), 'Kadıköy United')
    expect(within(playerTable()).getByRole('rowheader', { name: 'Serkan Acar' })).toBeInTheDocument()
    expect(within(playerTable()).queryByRole('rowheader', { name: 'Can Aydın' })).not.toBeInTheDocument()
  })

  it('starts with the own team, also when it plays away', async () => {
    db.users[0].memberships[0].team_name = 'Kadıköy United'
    await openOverview()
    expect(screen.getByLabelText('Team')).toHaveDisplayValue('Kadıköy United')
  })

  it('shows a player without values and has no button for a small line-up', async () => {
    server.use(
      http.get('*/api/matches/match-kadikoy', () =>
        HttpResponse.json({
          match_id: 'match-kadikoy',
          match_date: '2026-12-06',
          home_team: 'ITU Football',
          away_team: 'Kadıköy United',
          home_score: 0,
          away_score: 0,
          source: 'upload',
          has_tracking: false,
          season_label: '2026/27',
          periods: [1, 2],
          players: [{ player_id: 'new', name: 'Ali Kara', side: 'home', position: '-', shirt_number: null }],
        }),
      ),
    )
    await openOverview()
    expect(cells(/Ali Kara/)).toEqual(['–', '–', '–', '–', '–', '–', '–', '–'])
    expect(screen.queryByRole('button', { name: /Show all/ })).not.toBeInTheDocument()
  })

  it.each([
    ['LB', 'Can Aydın (LB)'],
    ['-', 'Can Aydın'],
  ])('labels a player with the position %s', (position, label) => {
    expect(playerLabel({ name: 'Can Aydın', position })).toBe(label)
  })
})

describe('player summary of a season (UC-06, FR-12)', () => {
  const choice = () => screen.getByLabelText('Matches')

  async function openSeason(path?: string, label = 'Season 2026/27') {
    const user = await openOverview(path)
    await user.selectOptions(choice(), label)
    await screen.findByRole('table', { name: /in the season/ })
    return user
  }

  it('starts with the match and goes back to it', async () => {
    const user = await openOverview()
    expect(choice()).toHaveDisplayValue('This match')
    await user.selectOptions(choice(), 'Season 2026/27')
    expect(await screen.findByRole('table', { name: 'Player summary of ITU Football in the season 2026/27' })).toBeVisible()
    expect(within(playerTable()).getAllByRole('columnheader').map((header) => header.textContent)).toEqual([
      'Player',
      'Matches',
      'Min',
      'Passes',
      'Prog. passes',
      'Shots',
      'Goals',
      'xG',
    ])
    await user.selectOptions(choice(), 'This match')
    expect(screen.getByRole('table', { name: 'Player summary of ITU Football' })).toBeInTheDocument()
  })

  it('adds up the matches of the season', async () => {
    const user = await openSeason()
    expect(screen.getByText(/2026\/27 · sums over the matches in your library \(2\)/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Show all 11 players' }))
    expect(playerRows()).toHaveLength(11)
    const parts = MATCHES.filter((match) => match.season_id === 'season-2026').map(
      (match) => createMetrics(match).players['player-9'],
    )
    const sum = (id: 'passes' | 'progressive_passes' | 'shots' | 'goals') =>
      String(parts.reduce((total, part) => total + part[id]!, 0))
    expect(cells(/Barış Güneş/).slice(0, 6)).toEqual([
      '2',
      '180',
      sum('passes'),
      sum('progressive_passes'),
      sum('shots'),
      sum('goals'),
    ])
  })

  it('shows no part of a sum when a match has no xG yet', async () => {
    const user = await openSeason()
    await user.click(screen.getByRole('button', { name: /Show all/ }))
    expect(cells(/Barış Güneş/).at(-1)).toBe('–')
    expect(screen.getByText(/the value is missing in at least one match/)).toBeInTheDocument()
  })

  it('has the players of the opponent with their own number of matches', async () => {
    const user = await openSeason()
    await user.selectOptions(screen.getByLabelText('Team'), 'Kadıköy United')
    await user.click(screen.getByRole('button', { name: /Show all/ }))
    expect(cells(/Serkan Acar/).slice(0, 2)).toEqual(['1', '90'])
    expect(screen.queryByText(/the value is missing/)).not.toBeInTheDocument()
  })

  it('uses the season of the match, not the one of the top bar', async () => {
    await openSeason('/matches/match-galata/overview', 'Season 2025/26')
    expect(screen.getByText(/2025\/26 · sums over the matches in your library \(1\)/)).toBeInTheDocument()
  })

  it('loads again after an error', async () => {
    server.use(
      http.get('*/api/teams/:team/seasons/:season/players', () => new HttpResponse(null, { status: 500 }), { once: true }),
    )
    const user = await openOverview()
    await user.selectOptions(choice(), 'Season 2026/27')
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('table', { name: /in the season/ })).toBeInTheDocument()
  })

  it('offers no season that the team does not have', async () => {
    db.users[0].memberships[0].seasons = [{ season_id: 'season-2025', label: '2025/26' }]
    await openOverview()
    expect(screen.queryByLabelText('Matches')).not.toBeInTheDocument()
  })
})

describe('the view of a player (UC-06 A2, FR-04)', () => {
  it('says that the own statistics are not available yet and asks for no metrics', async () => {
    let asked = false
    server.use(
      http.get('*/api/matches/:id/metrics', () => {
        asked = true
        return new HttpResponse(null, { status: 403 })
      }),
    )
    renderApp(OVERVIEW, { as: 'user-can' })
    expect(await screen.findByText(/Your own statistics .* are not available yet/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open the shared reports' })).toHaveAttribute('href', '/reports')
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(asked).toBe(false)
  })

  it('sends a player without a linked player to the coach', async () => {
    db.users[2].memberships[0].linked_player_id = null
    renderApp(OVERVIEW, { as: 'user-can' })
    expect(await screen.findByText(/coach has to link your account/)).toBeInTheDocument()
  })
})
