import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import type { PassNetworkData } from '../../api/types'
import { createMetrics, createPassNetwork } from '../../mocks/passes'
import { MATCHES } from '../../mocks/matches'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'

const PASSING = '/matches/match-kadikoy/passing'
const COMPARE = '/matches/match-kadikoy/compare'

async function openNetwork() {
  const user = renderApp(PASSING, { as: 'user-murat' })
  await screen.findByText(/Strongest link/)
  return user
}

const network = (team = 'ITU Football') => screen.getByRole('group', { name: `Pass network of ${team}` })
const nodes = () => within(network()).getAllByRole('img', { name: /^[^–]+: \d+ passes$/ })
const links = () => within(network()).queryAllByRole('img', { name: / – / })

function answerWith(data: PassNetworkData) {
  server.use(http.get('*/api/matches/:id/pass-network', () => HttpResponse.json(data)))
}

describe('pass network (UC-09, FR-20)', () => {
  it('draws the eleven players and the links of the API until the first substitution', async () => {
    await openNetwork()
    const data = createPassNetwork(MATCHES[0], { side: 'home', until_substitution: true })
    expect(nodes()).toHaveLength(11)
    expect(links()).toHaveLength(data.links.filter((link) => link.passes >= 4).length)
    expect(screen.getByText(/Until the first substitution \(min\. 62\)/)).toBeInTheDocument()
  })

  it('draws a wider link for more passes and names the strongest one', async () => {
    answerWith({
      first_substitution: null,
      nodes: [
        { player_id: 'player-8', x: 50, y: 20, passes: 30 },
        { player_id: 'player-10', x: 60, y: 40, passes: 20 },
        { player_id: 'player-9', x: 80, y: 34, passes: 5 },
      ],
      links: [
        { player_a: 'player-8', player_b: 'player-10', passes: 17 },
        { player_a: 'player-10', player_b: 'player-9', passes: 5 },
      ],
    })
    const user = await openNetwork()
    expect(screen.getByText('#8 Deniz Arslan – #10 Arda Çelik, 17 passes')).toBeInTheDocument()
    expect(screen.getByText(/made no substitution/)).toBeInTheDocument()

    const width = (name: RegExp) => Number(screen.getByRole('img', { name }).getAttribute('stroke-width'))
    expect(width(/Deniz Arslan – /)).toBeGreaterThan(width(/ – Barış Güneş/))

    await user.selectOptions(screen.getByLabelText('Min. passes'), '6')
    expect(links()).toHaveLength(1)
  })

  it('redraws the network for another team and period', async () => {
    const user = await openNetwork()
    await user.click(screen.getByRole('button', { name: 'Show opponent' }))
    expect(screen.getByLabelText('Team')).toHaveDisplayValue('Kadıköy United')
    expect(network('Kadıköy United')).toBeInTheDocument()
    expect(await screen.findByText(/min\. 58/)).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Team'), 'ITU Football')
    await user.selectOptions(screen.getByLabelText('Period'), '2nd half')
    const passes = createPassNetwork(MATCHES[0], { side: 'home', period: 2 }).nodes[1].passes
    expect(await screen.findByRole('img', { name: `Can Aydın: ${passes} passes` })).toBeInTheDocument()
    expect(screen.queryByText(/first substitution \(/)).not.toBeInTheDocument()
  })

  it('explains an empty network', async () => {
    answerWith({ first_substitution: null, nodes: [], links: [] })
    renderApp(PASSING, { as: 'user-murat' })
    expect(await screen.findByText('No passes in this period')).toBeInTheDocument()
  })

  it('says when no link reaches the minimum', async () => {
    answerWith({
      first_substitution: 62,
      nodes: [
        { player_id: 'player-8', x: 50, y: 20, passes: 1 },
        { player_id: 'player-10', x: 60, y: 40, passes: 1 },
      ],
      links: [{ player_a: 'player-8', player_b: 'player-10', passes: 2 }],
    })
    renderApp(PASSING, { as: 'user-murat' })
    expect(await screen.findByText(/No two players have 4 passes between them/)).toBeInTheDocument()
    expect(links()).toHaveLength(0)
  })

  it('loads again after an error', async () => {
    server.use(
      http.get('*/api/matches/:id/pass-network', () => new HttpResponse(null, { status: 500 }), { once: true }),
    )
    const user = renderApp(PASSING, { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByText(/Strongest link/)).toBeInTheDocument()
  })

  it('is closed to players', async () => {
    renderApp(PASSING, { as: 'user-can' })
    expect(await screen.findByRole('heading', { name: /do not have access/ })).toBeInTheDocument()
  })
})

describe('comparison (UC-09, FR-21)', () => {
  const values = (metric: string) =>
    within(screen.getByRole('region', { name: metric }))
      .getAllByRole('listitem')
      .map((item) => item.textContent)

  it('compares the two teams with the values of the API', async () => {
    renderApp(COMPARE, { as: 'user-selin' })
    await screen.findByRole('region', { name: 'Passes' })
    const { home, away } = createMetrics(MATCHES[0]).teams
    expect(values('Passes')).toEqual([`ITU Football${home.passes}`, `Kadıköy United${away.passes}`])
    expect(values('Possession')).toEqual([`ITU Football${home.possession}%`, `Kadıköy United${away.possession}%`])
    expect(values('xG')).toEqual(['ITU Football1.62', 'Kadıköy United2.48'])
  })

  it('asks for two players and then compares them', async () => {
    const user = renderApp(COMPARE, { as: 'user-murat' })
    await user.selectOptions(await screen.findByLabelText('Compare'), 'Players')
    expect(screen.getByText('Select two players to compare.')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Passes' })).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('First player'), 'Deniz Arslan (CM)')
    expect(screen.getByText('Select two players to compare.')).toBeInTheDocument()
    expect(
      within(screen.getByLabelText('Second player')).getByRole('option', { name: 'Deniz Arslan (CM)' }),
    ).toBeDisabled()

    await user.selectOptions(screen.getByLabelText('Second player'), 'Arda Çelik (CM)')
    expect(values('Shots')).toEqual(['Deniz Arslan2', 'Arda Çelik2'])
    expect(values('xG')).toEqual(['Deniz Arslan0.14', 'Arda Çelik0.27'])
    expect(screen.queryByRole('region', { name: 'Possession' })).not.toBeInTheDocument()
  })

  it('shows only the chosen metrics', async () => {
    const user = renderApp(COMPARE, { as: 'user-murat' })
    await user.click(await screen.findByLabelText('PPDA'))
    expect(values('PPDA')).toEqual(['ITU Football9.8', 'Kadıköy United13.4'])

    for (const box of screen.getAllByRole('checkbox', { checked: true })) await user.click(box)
    expect(screen.getByText('Select at least one metric.')).toBeInTheDocument()
  })

  it('shows a dash while the xG is missing', async () => {
    renderApp('/matches/match-moda/compare', { as: 'user-murat' })
    await screen.findByRole('region', { name: 'xG' })
    expect(values('xG')).toEqual(['Moda Athletic–', 'ITU Football–'])
  })

  it('loads again after an error', async () => {
    server.use(http.get('*/api/matches/:id/metrics', () => new HttpResponse(null, { status: 500 }), { once: true }))
    const user = renderApp(COMPARE, { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(screen.getByRole('region', { name: 'Passes' })).toBeInTheDocument())
  })
})
