import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { db } from '../../mocks/db'
import { server } from '../../mocks/server'
import { renderApp, submitLogin } from '../../test/renderApp'
import { recentMonths } from './format'

const row = (name: string) => within(screen.getByRole('row', { name: new RegExp(name) }))
const names = () => screen.queryAllByRole('rowheader').map((cell) => cell.firstChild?.textContent)
const tile = (label: string) => screen.getByText(label, { selector: 'dt' }).nextElementSibling?.textContent

type TestUser = ReturnType<typeof renderApp>

async function openTeams() {
  const user = renderApp('/admin/teams', { as: 'user-deniz' })
  await screen.findByRole('table')
  return user
}

async function openUsers() {
  const user = renderApp('/admin/users', { as: 'user-deniz' })
  await screen.findByRole('table')
  return user
}

async function setQuota(user: TestUser, team: string, amount: string) {
  await user.click(screen.getByRole('button', { name: `Edit the quota of ${team}` }))
  const field = screen.getByLabelText(`Monthly quota of ${team} in US dollars`)
  await user.clear(field)
  if (amount) await user.type(field, amount)
  await user.click(screen.getByRole('button', { name: 'Save' }))
}

afterEach(() => vi.unstubAllEnvs())

describe('access (FR-40)', () => {
  it.each(['user-murat', 'user-selin', 'user-can'])('refuses %s', async (as) => {
    renderApp('/admin/users', { as })
    expect(await screen.findByRole('heading', { name: /do not have access/ })).toBeInTheDocument()
  })

  it('opens the teams after sign-in and marks sample data', async () => {
    vi.stubEnv('VITE_ENABLE_MOCKS', 'true')
    const user = renderApp('/login')
    await submitLogin(user, 'deniz.yildiz@example.com')
    expect(await screen.findByRole('columnheader', { name: 'Monthly quota' })).toBeInTheDocument()
    expect(screen.getByText('Sample data')).toBeInTheDocument()
  })

  it('does not mark the data of a real server as sample', async () => {
    await openTeams()
    expect(screen.queryByText('Sample data')).not.toBeInTheDocument()
  })
})

describe('teams (UC-14)', () => {
  it('shows the totals and the figures of every team', async () => {
    await openTeams()
    expect(tile('Active users')).toBe('9')
    expect(tile('Teams')).toBe('5')
    expect(tile('Storage used')).toBe('2.0 GB')
    expect(tile('AI cost this month')).toBe('$40.70of $100.00 budget')
    const cells = row('ITU Football').getAllByRole('cell')
    expect(cells.map((cell) => cell.textContent)).toEqual(['3', '3', '75 MB', '52471K tokens', '$3.10', '$10.00Edit'])
    expect(screen.getByRole('rowheader', { name: /ITU Football ?Murat Kaya/ })).toBeInTheDocument()
  })

  it('orders the cost chart by cost', async () => {
    await openTeams()
    const chart = screen.getByRole('heading', { name: /AI cost per team/ }).closest('section')!
    const items = within(chart).getAllByRole('listitem')
    expect(items.map((item) => item.textContent)).toEqual([
      'Anadolu Youth Academy$18.70',
      'Boğaziçi Women$9.40',
      'Ankara Amateurs$6.30',
      'Ege Scouts$3.20',
      'ITU Football$3.10',
    ])
  })

  it('saves a new quota', async () => {
    const user = await openTeams()
    await setQuota(user, 'ITU Football', '12,50')
    expect(await screen.findByText(/quota of ITU Football is now \$12\.50 \(was \$10\.00\)/)).toHaveTextContent(
      'applies from the next AI request on',
    )
    await waitFor(() => expect(row('ITU Football').getByText('$12.50')).toBeInTheDocument())
    expect(db.quotas['team-itu']).toBe(12.5)
  })

  it('warns when the new quota is already used', async () => {
    const user = await openTeams()
    await setQuota(user, 'Anadolu Youth Academy', '15')
    expect(await screen.findByText(/is now \$15\.00 \(was \$25\.00\)/)).toHaveTextContent(
      `already used $18.70, so its AI requests are refused until the end of ${recentMonths()[0].label}`,
    )
    expect(await screen.findByText('quota used up')).toBeInTheDocument()
  })

  it.each(['-5', 'abc', ''])('refuses the quota "%s" and keeps the old one (E1)', async (amount) => {
    const user = await openTeams()
    await setQuota(user, 'ITU Football', amount)
    expect(screen.getByRole('alert')).toHaveTextContent('Enter an amount of 0 or more')
    expect(db.quotas['team-itu']).toBe(10)
    await user.keyboard('{Escape}')
    expect(row('ITU Football').getByText('$10.00')).toBeInTheDocument()
  })

  it('shows why the server refused a quota', async () => {
    server.use(
      http.put('*/api/admin/teams/:id/quota', () =>
        HttpResponse.json({ code: 'invalid_quota', message: 'Too much.' }, { status: 422 }),
      ),
    )
    const user = await openTeams()
    await setQuota(user, 'ITU Football', '900000')
    expect(await screen.findByRole('alert')).toHaveTextContent('Too much.')
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows another month without its quota', async () => {
    const user = await openTeams()
    const [, last, , , older] = recentMonths()
    await user.selectOptions(screen.getByLabelText('Month'), last.label)
    expect(await screen.findByText(`AI cost in ${last.label}`)).toBeInTheDocument()
    expect(row('ITU Football').getByText('$2.48')).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Monthly quota' })).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Month'), older.label)
    expect(await screen.findByText('No AI cost in this month.')).toBeInTheDocument()
  })

  it('searches by team, coach and e-mail', async () => {
    const user = await openTeams()
    const search = screen.getByLabelText('Search team, coach or e-mail')
    await user.type(search, 'bogazici')
    expect(names()).toEqual(['Boğaziçi Women'])
    await user.clear(search)
    await user.type(search, 'berk.tunc@')
    expect(names()).toEqual(['Ege Scouts'])
    await user.type(search, 'zzz')
    expect(screen.getByText('No team matches the search.')).toBeInTheDocument()
    expect(tile('Teams')).toBe('5')
  })

  it('shows a new team with the default quota', async () => {
    db.users[3].memberships.push({
      membership_id: 'm-new',
      team_id: 'team-new',
      team_name: 'New Team',
      role: 'player',
      linked_player_id: null,
      seasons: [],
    })
    await openTeams()
    expect(row('New Team').getByText('No coach')).toBeInTheDocument()
    expect(row('New Team').getByText('$5.00')).toBeInTheDocument()
  })

  it('says when there are no teams, and loads again after an error', async () => {
    server.use(
      http.get('*/api/admin/usage', () => new HttpResponse(null, { status: 500 }), { once: true }),
      http.get('*/api/admin/usage', () =>
        HttpResponse.json({ active_users: 1, monthly_budget_usd: 100, teams: [] }),
      ),
    )
    const user = renderApp('/admin', { as: 'user-deniz' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('There are no teams yet.')).toBeInTheDocument()
  })
})

describe('users (UC-15)', () => {
  it('lists the users with team, role and status', async () => {
    await openUsers()
    expect(screen.getByRole('heading', { name: 'Users (10)' })).toBeInTheDocument()
    expect(screen.getByLabelText('Role of Murat Kaya in ITU Football')).toHaveValue('coach')
    expect(row('Okan Uysal').getByText('Deactivated')).toBeInTheDocument()
    expect(row('Elif Demir').getByText('No team')).toBeInTheDocument()
    expect(row('Deniz Yıldız').getByText('Administrator')).toBeInTheDocument()
  })

  it('searches by name, e-mail and team (A1)', async () => {
    const user = await openUsers()
    const search = screen.getByLabelText('Search name, e-mail or team')
    await user.type(search, 'itu football')
    expect(names()).toEqual(['Murat Kaya', 'Selin Ateş', 'Can Aydın'])
    await user.clear(search)
    await user.type(search, 'nobody')
    expect(screen.getByText('No user matches the search.')).toBeInTheDocument()
  })

  it('changes the role in a team', async () => {
    const user = await openUsers()
    await user.selectOptions(screen.getByLabelText('Role of Can Aydın in ITU Football'), 'analyst')
    expect(await screen.findByText('Can Aydın is now analyst of ITU Football.')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText('Role of Can Aydın in ITU Football')).toHaveValue('analyst'))
  })

  it('keeps the role when the change fails', async () => {
    server.use(http.patch('*/api/admin/memberships/:id', () => new HttpResponse(null, { status: 500 })))
    const user = await openUsers()
    await user.selectOptions(screen.getByLabelText('Role of Can Aydın in ITU Football'), 'analyst')
    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong')
    expect(screen.getByLabelText('Role of Can Aydın in ITU Football')).toHaveValue('player')
  })

  it('asks before it deactivates a user, who then cannot sign in', async () => {
    const user = await openUsers()
    await user.click(screen.getByRole('button', { name: 'Deactivate: Can Aydın' }))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(row('Can Aydın').getByText('Active')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Deactivate: Can Aydın' }))
    await user.click(screen.getByRole('button', { name: 'Deactivate' }))
    expect(await screen.findByText('The account of Can Aydın is deactivated.')).toBeInTheDocument()
    await waitFor(() => expect(row('Can Aydın').getByText('Deactivated')).toBeInTheDocument())

    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    await submitLogin(user, 'can.aydin@itu.edu.tr')
    expect(await screen.findByRole('alert')).toHaveTextContent('This account is deactivated')
  })

  it('ends the session of a deactivated user', async () => {
    db.users.find((u) => u.user_id === 'user-can')!.is_deactivated = true
    renderApp('/matches', { as: 'user-can' })
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('activates a user again', async () => {
    const user = await openUsers()
    await user.click(screen.getByRole('button', { name: 'Activate: Okan Uysal' }))
    await user.click(screen.getByRole('button', { name: 'Activate' }))
    await waitFor(() => expect(row('Okan Uysal').getByText('Active')).toBeInTheDocument())
  })

  it('refuses to remove the last administrator (E1)', async () => {
    const user = await openUsers()
    expect(screen.queryByRole('button', { name: 'Deactivate: Deniz Yıldız' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove administrator: Deniz Yıldız' }))
    await user.click(screen.getByRole('button', { name: 'Remove role' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('This is the last administrator')
    expect(row('Deniz Yıldız').getByText('Administrator')).toBeInTheDocument()
  })

  it('warns before a member of a team becomes an administrator', async () => {
    const user = await openUsers()
    await user.click(screen.getByRole('button', { name: 'Make administrator: Murat Kaya' }))
    expect(screen.getByText(/Murat Kaya then loses access to the pages of the team/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Make administrator: Elif Demir' }))
    expect(screen.queryByText(/loses access to the pages of the team/)).not.toBeInTheDocument()
  })

  it('hands the administrator role over and then leaves the panel', async () => {
    const user = await openUsers()
    await user.click(screen.getByRole('button', { name: 'Make administrator: Elif Demir' }))
    await user.click(screen.getByRole('button', { name: 'Make administrator' }))
    expect(await screen.findByText('Elif Demir is now an administrator.')).toBeInTheDocument()
    await waitFor(() => expect(row('Elif Demir').getByText('Administrator')).toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: 'Remove administrator: Deniz Yıldız' }))
    expect(screen.getByText(/You then lose access to this panel/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove role' }))
    expect(await screen.findByRole('heading', { name: 'Create a team' })).toBeInTheDocument()
  })

  it('loads again after an error', async () => {
    server.use(http.get('*/api/admin/users', () => new HttpResponse(null, { status: 500 }), { once: true }))
    const user = renderApp('/admin/users', { as: 'user-deniz' })
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('table')).toBeInTheDocument()
  })
})

describe('monitoring', () => {
  it('links to a dashboard only when its address is known', async () => {
    vi.stubEnv('VITE_GRAFANA_URL', 'https://grafana.example.com')
    vi.stubEnv('VITE_LANGFUSE_URL', '')
    const user = await openTeams()
    await user.click(screen.getByRole('link', { name: 'Monitoring' }))
    expect(screen.getByRole('link', { name: 'Open in a new tab' })).toHaveAttribute('href', 'https://grafana.example.com')
    expect(screen.getByText('Not connected yet')).toBeInTheDocument()
  })
})
