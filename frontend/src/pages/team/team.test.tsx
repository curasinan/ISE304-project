import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { db, SAMPLE_PASSWORD } from '../../mocks/db'
import { server } from '../../mocks/server'
import { renderApp } from '../../test/renderApp'
import { nextSeason } from './season'

const row = (name: string | RegExp) => within(screen.getByRole('rowheader', { name }).closest('tr')!)
const status = (text: string | RegExp) => screen.findByText(text, { selector: '[role=status]' })

async function open(as = 'user-murat') {
  const user = renderApp('/team', { as })
  await screen.findByRole('table')
  return user
}

/** A second player account that is not linked yet. */
function addTolga() {
  db.users.push({
    user_id: 'user-tolga',
    name: 'Tolga Uçar',
    email: 'tolga.ucar@itu.edu.tr',
    is_admin: false,
    password: SAMPLE_PASSWORD,
    memberships: [{ ...db.users[2].memberships[0], membership_id: 'm-4', linked_player_id: null }],
  })
}

beforeEach(() => {
  vi.spyOn(console, 'info').mockImplementation(() => {})
})
afterEach(() => vi.restoreAllMocks())

describe('member list (UI-02)', () => {
  it('shows a coach the members, the invitations and the summary', async () => {
    await open()
    expect(screen.getByRole('heading', { level: 1, name: 'ITU Football' })).toBeInTheDocument()
    expect(screen.getByText('Season 2026/27 · 3 members · 2 pending invitations')).toBeInTheDocument()
    expect(row(/Murat Kaya/).getByText('(you)')).toBeInTheDocument()
    expect(row(/Murat Kaya/).getByText('coach')).toBeInTheDocument()
    expect(row(/Selin Ateş/).getByRole('combobox', { name: 'Role of Selin Ateş' })).toHaveValue('analyst')
    expect(row(/kerem.demir/).getByText('Invitation pending')).toBeInTheDocument()
    expect(row(/yusuf.polat/).getByText('Expired')).toBeInTheDocument()
    expect(await screen.findByText('Matches in 2026/27')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Matches in 2026/27').nextElementSibling).toHaveTextContent('2'))
  })

  it('gives the own account no controls, so a coach cannot lose the team by mistake', async () => {
    await open()
    expect(row(/Murat Kaya/).queryByRole('combobox')).not.toBeInTheDocument()
    expect(row(/Murat Kaya/).queryByRole('button')).not.toBeInTheDocument()
  })

  it.each(['user-selin', 'user-can'])('is read-only for %s (UC-03 E1)', async (as) => {
    await open(as)
    expect(within(screen.getByRole('table')).getAllByRole('rowheader')).toHaveLength(3)
    expect(await row(/Can Aydın/).findByText('#3 Can Aydın (LB)')).toBeInTheDocument()
    expect(within(screen.getByRole('table')).queryByRole('combobox')).not.toBeInTheDocument()
    expect(within(screen.getByRole('main')).queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('E-mail address')).not.toBeInTheDocument()
    expect(screen.queryByText(/kerem.demir/)).not.toBeInTheDocument()
  })

  it('can load the list again after an error', async () => {
    server.use(
      http.get('*/api/teams/:id/members', () => HttpResponse.json({ code: 'x', message: 'Broken.' }, { status: 500 }), {
        once: true,
      }),
    )
    const user = renderApp('/team', { as: 'user-murat' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Broken.')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('table')).toBeInTheDocument()
  })
})

describe('invitations (FR-05)', () => {
  it('invites a person with a role', async () => {
    const user = await open()
    await user.type(screen.getByLabelText('E-mail address'), 'Yeni.Uye@itu.edu.tr')
    await user.selectOptions(screen.getByRole('combobox', { name: 'Role' }), 'analyst')
    expect(screen.getByText(/^Analyst:/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send invitation' }))

    expect(await status('The invitation to yeni.uye@itu.edu.tr was sent.')).toBeInTheDocument()
    expect(row(/yeni.uye/).getByText('Invitation pending')).toBeInTheDocument()
    expect(row(/yeni.uye/).getByText('analyst')).toBeInTheDocument()
    expect(screen.getByText(/3 pending invitations/)).toBeInTheDocument()
    expect(screen.getByLabelText('E-mail address')).toHaveValue('')
    expect(db.invitations.at(-1)).toMatchObject({ email: 'yeni.uye@itu.edu.tr', role: 'analyst', status: 'pending' })
  })

  it('sends nothing for an invalid address and explains a refused one', async () => {
    const user = await open()
    const field = screen.getByLabelText('E-mail address')
    await user.type(field, 'not-an-address')
    await user.click(screen.getByRole('button', { name: 'Send invitation' }))
    expect(field).toHaveAccessibleDescription('Enter a valid e-mail address.')
    expect(db.invitations).toHaveLength(3)

    await user.clear(field)
    await user.type(field, 'selin.ates@itu.edu.tr')
    await user.click(screen.getByRole('button', { name: 'Send invitation' }))
    await waitFor(() => expect(field).toHaveAccessibleDescription('This person is already in the team.'))
  })

  it('shows an error that is not about the address above the form', async () => {
    const user = await open()
    server.use(
      http.post('*/api/teams/:id/invitations', () =>
        HttpResponse.json({ code: 'forbidden', message: 'Not allowed.' }, { status: 403 }),
      ),
    )
    await user.type(screen.getByLabelText('E-mail address'), 'a@b.co')
    await user.click(screen.getByRole('button', { name: 'Send invitation' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Not allowed.')
    expect(screen.getByLabelText('E-mail address')).toHaveValue('a@b.co')
  })

  it('cancels a pending invitation (UC-03 A2)', async () => {
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'Cancel: kerem.demir@itu.edu.tr' }))
    expect(await status(/kerem.demir@itu.edu.tr is cancelled/)).toBeInTheDocument()
    expect(screen.queryByRole('rowheader', { name: /kerem.demir/ })).not.toBeInTheDocument()
  })

  it('sends an expired invitation again (UC-03 E2)', async () => {
    const user = await open()
    expect(screen.queryByRole('button', { name: 'Send again: kerem.demir@itu.edu.tr' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Send again: yusuf.polat@itu.edu.tr' }))
    expect(await status(/new invitation was sent to yusuf.polat/)).toBeInTheDocument()
    expect(row(/yusuf.polat/).getByText('Invitation pending')).toBeInTheDocument()
    expect(row(/yusuf.polat/).getByText('player')).toBeInTheDocument()
  })
})

describe('changes of a member (FR-04)', () => {
  it('changes the role; a player who gets another role loses the link', async () => {
    const user = await open()
    await user.selectOptions(screen.getByRole('combobox', { name: 'Role of Can Aydın' }), 'analyst')
    expect(await status('Can Aydın is now analyst.')).toBeInTheDocument()
    expect(row(/Can Aydın/).queryByRole('combobox', { name: /Linked/ })).not.toBeInTheDocument()
    expect(db.users[2].memberships[0]).toMatchObject({ role: 'analyst', linked_player_id: null })
  })

  it('removes a member only after a confirmation', async () => {
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'Remove: Selin Ateş' }))
    const confirm = () => within(screen.getByRole('group', { name: 'Confirm the removal' }))
    expect(confirm().getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.click(confirm().getByRole('button', { name: 'Cancel' }))
    expect(db.users[1].memberships).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'Remove: Selin Ateş' }))
    await user.click(confirm().getByRole('button', { name: 'Remove member' }))
    expect(await status('Selin Ateş is no longer in the team.')).toBeInTheDocument()
    expect(screen.queryByRole('rowheader', { name: /Selin/ })).not.toBeInTheDocument()
    expect(db.users[1].memberships).toHaveLength(0)
  })

  it('shows why the server refuses a change', async () => {
    const user = await open()
    server.use(
      http.patch('*/api/teams/:id/members/:member', () =>
        HttpResponse.json({ code: 'last_coach', message: 'A team needs at least one coach.' }, { status: 409 }),
      ),
    )
    await user.selectOptions(screen.getByRole('combobox', { name: 'Role of Selin Ateş' }), 'player')
    expect(await screen.findByRole('alert')).toHaveTextContent('A team needs at least one coach.')
    expect(screen.getByRole('combobox', { name: 'Role of Selin Ateş' })).toHaveValue('analyst')
  })
})

describe('linked player (UC-03 A3)', () => {
  const select = () => screen.findByRole<HTMLSelectElement>('combobox', { name: 'Linked player of Tolga Uçar' })

  it('links a player account and removes the link again', async () => {
    addTolga()
    const user = await open()
    expect(screen.getByText(/Not linked to a player of the match data yet: Tolga Uçar\./)).toBeInTheDocument()
    await waitFor(async () => expect(await select()).toBeEnabled())
    // The own team is the first group.
    expect(within(await select()).getAllByRole('group')[0]).toHaveAttribute('label', 'ITU Football')

    await user.selectOptions(await select(), '#7 Tolga Uçar (RW)')
    expect(await status('Tolga Uçar is linked to Tolga Uçar.')).toBeInTheDocument()
    expect(await select()).toHaveValue('player-7')
    expect(screen.queryByText(/Not linked to a player/)).not.toBeInTheDocument()

    await user.selectOptions(await select(), 'Remove the link')
    expect(await status('Tolga Uçar is no longer linked to a player.')).toBeInTheDocument()
    expect(await select()).toHaveValue('')
  })

  it('says when there are no matches and keeps a link that is not in them', async () => {
    addTolga()
    server.use(http.get('*/api/matches', () => HttpResponse.json([])))
    await open()
    expect(await row(/Tolga Uçar/).findByText('No players in the matches yet')).toBeInTheDocument()
    expect(row(/Can Aydın/).getByRole('combobox', { name: /Linked/ })).toHaveDisplayValue('Linked, not in the matches')
  })

  it('can load the players again after an error', async () => {
    server.use(
      http.get('*/api/matches/:id', () => HttpResponse.json({ code: 'x', message: 'Broken.' }, { status: 500 })),
    )
    const user = await open()
    expect(await screen.findByRole('alert')).toHaveTextContent('The players of the matches could not be loaded.')
    server.resetHandlers()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() =>
      expect(row(/Can Aydın/).getByRole('combobox', { name: /Linked/ })).toHaveDisplayValue('#3 Can Aydın (LB)'),
    )
  })
})

describe('seasons and teams', () => {
  it('adds a season and opens it', async () => {
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'New season' }))
    expect(screen.getByLabelText('Season')).toHaveValue('2027/28')
    await user.click(screen.getByRole('button', { name: 'Add season' }))
    expect(await screen.findByText(/^Season 2027\/28 · 3 members/)).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Team and season' })).toHaveDisplayValue('ITU Football · 2027/28')
    expect(screen.queryByRole('button', { name: 'Add season' })).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Matches in 2027/28').nextElementSibling).toHaveTextContent('0'))
  })

  it('refuses an empty season and one that exists', async () => {
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'New season' }))
    const field = screen.getByLabelText('Season')
    await user.clear(field)
    await user.click(screen.getByRole('button', { name: 'Add season' }))
    expect(field).toHaveAccessibleDescription('Enter a season.')
    await user.type(field, '2026/27')
    await user.click(screen.getByRole('button', { name: 'Add season' }))
    await waitFor(() => expect(field).toHaveAccessibleDescription('The team has this season already.'))
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByLabelText('Season')).not.toBeInTheDocument()
  })

  it('opens the page for another team', async () => {
    const user = await open()
    await user.click(screen.getByRole('button', { name: 'Create team' }))
    expect(await screen.findByRole('heading', { name: 'Create a team' })).toBeInTheDocument()
  })

  it.each([
    ['2026/27', '2027/28'],
    ['2098/99', '2099/00'],
    ['Spring', ''],
    [undefined, ''],
  ])('suggests the season after %s', (label, next) => {
    expect(nextSeason(label)).toBe(next)
  })
})
