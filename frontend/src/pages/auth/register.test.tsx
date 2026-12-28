import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderApp, submitLogin } from '../../test/renderApp'

type User = ReturnType<typeof renderApp>

async function submitRegistration(user: User, name: string, password: string, email?: string) {
  if (name) await user.type(await screen.findByLabelText('Name'), name)
  if (email) await user.type(screen.getByLabelText('E-mail address'), email)
  if (password) await user.type(screen.getByLabelText('Password'), password)
  await user.click(screen.getByRole('button', { name: 'Create account' }))
}

describe('create an account (UC-01)', () => {
  it('creates the account, then the new user signs in and creates a team', async () => {
    const user = renderApp('/register')
    await submitRegistration(user, 'Ada Test', 'kickoff2026', 'ada@example.com')

    expect(await screen.findByText(/Your account was created/)).toBeInTheDocument()
    expect(screen.getByLabelText('E-mail address')).toHaveValue('ada@example.com')
    await submitLogin(user, 'ada@example.com', 'kickoff2026')

    await user.click(await screen.findByRole('button', { name: 'Create team' }))
    expect(screen.getByText('Enter a team name.')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Team name'), 'Ada United')
    await user.click(screen.getByRole('button', { name: 'Create team' }))

    expect(await screen.findByRole('heading', { name: 'Ada United' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: /Ada United/, selected: true })).toBeInTheDocument()
  })

  it('marks every wrong field', async () => {
    const user = renderApp('/register')
    await submitRegistration(user, '', 'short', 'not-an-address')
    for (const label of ['Name', 'E-mail address', 'Password']) {
      expect(screen.getByLabelText(label)).toBeInvalid()
    }
  })

  it('shows a duplicate e-mail address at its field', async () => {
    const user = renderApp('/register')
    await submitRegistration(user, 'Murat', 'kickoff2026', 'murat.kaya@itu.edu.tr')
    expect(await screen.findByText('An account with this e-mail address already exists.')).toBeInTheDocument()
    expect(screen.getByLabelText('E-mail address')).toBeInvalid()
  })
})

describe('open an invitation (UC-01 A1, UC-03 A1)', () => {
  it('fixes the e-mail address and adds the new account to the team', async () => {
    const user = renderApp('/invitations/sample-invitation')
    expect(await screen.findByRole('heading', { name: 'Join ITU Football' })).toBeInTheDocument()
    expect(screen.getByLabelText('E-mail address')).toHaveAttribute('readonly')

    await submitRegistration(user, 'Kerem Demir', 'kickoff2026')
    await screen.findByText(/Your account was created/)
    await submitLogin(user, 'kerem.demir@itu.edu.tr', 'kickoff2026')
    expect(await screen.findByRole('heading', { name: 'ITU Football' })).toBeInTheDocument()
    expect(within(screen.getAllByRole('banner')[0]).getByText('player')).toBeInTheDocument()
  })

  it('lets an existing user sign in and accept', async () => {
    const user = renderApp('/invitations/analyst-invitation')
    await user.click(await screen.findByRole('link', { name: 'Sign in to accept' }))
    await submitLogin(user, 'elif.demir@example.com')
    await user.click(await screen.findByRole('button', { name: 'Accept invitation' }))
    expect(await screen.findByRole('heading', { name: 'ITU Football' })).toBeInTheDocument()
    expect(within(screen.getAllByRole('banner')[0]).getByText('analyst')).toBeInTheDocument()
  })

  it('refuses an invitation of somebody else', async () => {
    const user = renderApp('/invitations/analyst-invitation', { as: 'user-can' })
    await user.click(await screen.findByRole('button', { name: 'Accept invitation' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('was sent to elif.demir@example.com')
  })

  it('explains that an invitation has expired', async () => {
    renderApp('/invitations/expired-invitation')
    expect(await screen.findByRole('alert')).toHaveTextContent('This invitation link has expired.')
  })
})
