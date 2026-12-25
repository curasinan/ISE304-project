import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'
import { db } from '../../mocks/db'
import { server } from '../../mocks/server'
import { renderApp, submitLogin } from '../../test/renderApp'

describe('reset the password (UC-02)', () => {
  it.each(['murat.kaya@itu.edu.tr', 'nobody@example.com'])('shows the same confirmation for %s', async (email) => {
    vi.spyOn(console, 'info').mockImplementation(() => {})
    const user = renderApp('/forgot-password')
    await user.type(await screen.findByLabelText('E-mail address'), email)
    await user.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(await screen.findByRole('status')).toHaveTextContent('If an account exists for this address')
  })

  it('checks the address and reports a failed request', async () => {
    server.use(http.post('*/api/auth/forgot-password', () => new HttpResponse(null, { status: 500 })))
    const user = renderApp('/forgot-password')
    await user.click(await screen.findByRole('button', { name: 'Send reset link' }))
    expect(screen.getByLabelText('E-mail address')).toBeInvalid()
    await user.type(screen.getByLabelText('E-mail address'), 'murat.kaya@itu.edu.tr')
    await user.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Something went wrong.')
  })

  it('changes the password, and the new one works', async () => {
    db.resetTokens.push({ token: 'reset-1', user_id: 'user-murat', used: false })
    const user = renderApp('/reset-password/reset-1')
    const field = await screen.findByLabelText('New password')
    await user.type(field, 'short')
    await user.click(screen.getByRole('button', { name: 'Save new password' }))
    expect(field).toBeInvalid()

    await user.clear(field)
    await user.type(field, 'kickoff2026')
    await user.click(screen.getByRole('button', { name: 'Save new password' }))
    expect(await screen.findByText(/Your password was changed/)).toBeInTheDocument()
    await submitLogin(user, 'murat.kaya@itu.edu.tr', 'kickoff2026')
    expect(await screen.findByRole('heading', { name: 'Matches' })).toBeInTheDocument()
  })

  it('offers a new link when the link was already used', async () => {
    db.resetTokens.push({ token: 'reset-1', user_id: 'user-murat', used: true })
    const user = renderApp('/reset-password/reset-1')
    await user.type(await screen.findByLabelText('New password'), 'kickoff2026')
    await user.click(screen.getByRole('button', { name: 'Save new password' }))
    expect(await screen.findByRole('link', { name: 'Request a new link' })).toBeInTheDocument()
  })
})
