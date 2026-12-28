import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { ScoutingPlayer } from '../../api/types'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'

const PLAYER: ScoutingPlayer = {
  profile_id: 'season-1:player-1',
  origin: 'library',
  name: 'Test Player',
  team: 'Test FC',
  competition: null,
  season: '2026/27',
  gender: null,
  position: null,
  matches: 2,
  minutes: 180,
  totals: { passes: 96 },
  profile: { passes: 48, passing_accuracy: 88.5, xg: null },
}

async function openScouting(as = 'user-selin') {
  const user = renderApp('/scouting', { as })
  await screen.findByRole('list', { name: 'Players' })
  return user
}

type User = Awaited<ReturnType<typeof openScouting>>

const players = () => within(screen.getByRole('list', { name: 'Players' }))
const search = (user: User, text: string) =>
  user.type(screen.getByLabelText('Search name, team, competition or season'), text)
const rows = () => within(screen.getByRole('table', { name: 'Similar players' })).getAllByRole('row').slice(1)
const scores = () => rows().slice(1).map((row) => Number(within(row).getAllByRole('cell')[1].textContent))

async function selectPlayer(user: User, text: string, name: RegExp) {
  await search(user, text)
  await waitFor(() => expect(players().getAllByRole('button')).toHaveLength(1))
  await user.click(players().getByRole('button', { name }))
}

describe('player search (UC-13, FR-34)', () => {
  it('lists the players of the own matches first and says where the data are from', async () => {
    await openScouting()
    const buttons = players().getAllByRole('button')
    expect(buttons[0]).toHaveTextContent('From your matches')
    expect(buttons.at(-1)).not.toHaveTextContent('From your matches')
    expect(screen.getByText(/all players and numbers are invented/)).toBeInTheDocument()
    expect(screen.getByText('Choose a player to see the most similar ones.')).toBeInTheDocument()
  })

  it('finds a player without regard to accents', async () => {
    const user = await openScouting()
    await search(user, 'sahin 2026')
    await waitFor(() => expect(players().getAllByRole('button')).toHaveLength(1))
    expect(players().getByRole('button')).toHaveTextContent('Emre ŞahinGK · ITU Football · 2026/27')
  })

  it('says that no player was found and keeps the search field (A1)', async () => {
    const user = await openScouting()
    await search(user, 'nobody')
    expect(await screen.findByText('No player found.')).toBeInTheDocument()
    expect(screen.getByLabelText('Search name, team, competition or season')).toHaveValue('nobody')
  })

  it('says how many players are not in the list and shows the attribution (NFR-17)', async () => {
    server.use(
      http.get('*/api/scouting/players', () =>
        HttpResponse.json({ attribution: 'Data by the source.', total: 4516, players: [PLAYER] }),
      ),
    )
    await openScouting()
    expect(screen.getByText('The first 1 of 4,516 players. Search to see others.')).toBeInTheDocument()
    expect(screen.getByText('Data by the source.')).toBeInTheDocument()
  })

  it('offers to try again when the list cannot be loaded', async () => {
    server.use(http.get('*/api/scouting/players', () => new HttpResponse(null, { status: 500 }), { once: true }))
    const user = renderApp('/scouting', { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('list', { name: 'Players' })).toBeInTheDocument()
  })

  it('is closed for players (FR-04)', async () => {
    renderApp('/scouting', { as: 'user-can' })
    expect(await screen.findByRole('heading', { name: /do not have access/ })).toBeInTheDocument()
  })
})

describe('similar players (UC-13, FR-33)', () => {
  it('shows five players with their score, the most similar one first', async () => {
    const user = await openScouting()
    await selectPlayer(user, 'lindqvist', /Tomas Lindqvist/)
    expect(await screen.findByRole('table', { name: 'Similar players' })).toBeInTheDocument()
    expect(rows()).toHaveLength(6)
    expect(rows()[0]).toHaveTextContent(/Tomas Lindqvist.*selected2,610/)
    expect(scores()).toEqual([...scores()].sort((a, b) => b - a))
    expect(scores().every((score) => score > 0 && score <= 1)).toBe(true)
    expect(screen.getByText(/it is not a percentage/)).toBeInTheDocument()
  })

  it('compares an open data player with the same gender until the filter changes', async () => {
    const user = await openScouting()
    await selectPlayer(user, 'lindqvist', /Tomas Lindqvist/)
    await screen.findByRole('table', { name: 'Similar players' })
    const filter = screen.getByLabelText('Open data')
    expect(filter).toHaveDisplayValue('Men')
    expect(within(filter).queryByRole('option', { name: 'Women and men' })).not.toBeInTheDocument()
    expect(screen.queryByText('Clara Monteiro')).not.toBeInTheDocument()
    await user.selectOptions(filter, 'Women')
    expect(await screen.findByText('Clara Monteiro')).toBeInTheDocument()
  })

  it('sends the number, the gender and the encoded ID', async () => {
    const urls: URL[] = []
    server.use(
      http.get('*/api/scouting/players', () => HttpResponse.json({ attribution: '', total: 1, players: [PLAYER] })),
      http.get('*/api/scouting/players/:id/similar', ({ request }) => {
        urls.push(new URL(request.url))
        return HttpResponse.json({ attribution: '', player: PLAYER, similar: [] })
      }),
    )
    const user = await openScouting()
    await user.click(players().getByRole('button', { name: /Test Player/ }))
    expect(await screen.findByText('No similar player found.')).toBeInTheDocument()
    expect(urls[0].pathname).toMatch(/\/season-1%3Aplayer-1\/similar$/)
    expect(Object.fromEntries(urls[0].searchParams)).toEqual({ team_id: 'team-itu', k: '5' })
    await user.selectOptions(screen.getByLabelText('Number of players'), '12')
    await user.selectOptions(screen.getByLabelText('Open data'), 'Women')
    await waitFor(() =>
      expect(Object.fromEntries(urls.at(-1)!.searchParams)).toEqual({ team_id: 'team-itu', k: '12', gender: 'female' }),
    )
  })

  it('says that a player has too few matches for a profile (E1)', async () => {
    const user = await openScouting()
    await selectPlayer(user, 'sahin 2025', /Emre Şahin/)
    expect(await screen.findByText(/too few matches for a profile/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })
})

describe('comparison of two players (UC-13 step 6, FR-21)', () => {
  it('needs two players and draws their values per 90 minutes', async () => {
    const user = await openScouting()
    await selectPlayer(user, 'lindqvist', /Tomas Lindqvist/)
    expect(await screen.findByText('Select two players in the table to compare them.')).toBeInTheDocument()
    expect(screen.getByLabelText('Compare Tomas Lindqvist')).toBeChecked()
    await user.click(screen.getByLabelText('Compare Joao Ferrim'))

    const clearances = within(screen.getByRole('region', { name: 'Clearances' })).getAllByRole('listitem')
    expect(clearances.map((item) => item.textContent)).toEqual(['Tomas Lindqvist4.4', 'Joao Ferrim5.1'])
    expect(screen.getByRole('region', { name: 'Distance from the own goal line' })).toHaveTextContent('34 m')

    const others = screen.getAllByRole('checkbox').filter((box) => !(box as HTMLInputElement).checked)
    expect(others.length).toBeGreaterThan(0)
    for (const box of others) expect(box).toBeDisabled()
    await user.click(screen.getByLabelText('Compare Tomas Lindqvist'))
    for (const box of others) expect(box).toBeEnabled()
  })

  it('drops a compared player who is no longer in the list', async () => {
    const user = await openScouting()
    await selectPlayer(user, 'lindqvist', /Tomas Lindqvist/)
    await user.click(await screen.findByLabelText('Compare Joao Ferrim'))
    expect(screen.getByRole('region', { name: 'Clearances' })).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Open data'), 'Women')
    expect(await screen.findByText('Select two players in the table to compare them.')).toBeInTheDocument()
  })

  it('shows a dash for a value that the source does not record', async () => {
    const user = await openScouting()
    await selectPlayer(user, 'ozdemir 2026', /Kaan Özdemir/)
    await user.click(await screen.findByLabelText(/^Compare Milo Brandt/))
    const dribbles = within(screen.getByRole('region', { name: 'Dribbles' })).getAllByRole('listitem')
    expect(dribbles[0]).toHaveTextContent('Kaan Özdemir–')
  })
})
