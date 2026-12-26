import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { server } from '../../mocks/server'
import { renderApp, submitLogin } from '../../test/renderApp'

describe('sign in (UC-01)', () => {
  it.each([
    ['murat.kaya@itu.edu.tr', 'Matches'],
    ['deniz.yildiz@example.com', 'Admin panel'],
    ['elif.demir@example.com', 'Create a team'],
  ])('takes %s to the start page "%s"', async (email, title) => {
    const user = renderApp('/')
    await submitLogin(user, email)
    expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument()
  })

  it('shows one general message for wrong credentials', async () => {
    const user = renderApp('/login')
    await submitLogin(user, 'murat.kaya@itu.edu.tr', 'wrong-password1')
    expect(await screen.findByRole('alert')).toHaveTextContent('The e-mail address or the password is not correct.')
    expect(screen.queryByText(/session has expired/)).not.toBeInTheDocument()
  })

  it('asks for both fields before calling the API', async () => {
    const user = renderApp('/login')
    await user.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Enter your e-mail address and your password.')
  })

  it('explains that the server cannot be reached', async () => {
    server.use(http.post('*/api/auth/token', () => HttpResponse.error()))
    const user = renderApp('/login')
    await submitLogin(user, 'murat.kaya@itu.edu.tr')
    expect(await screen.findByRole('alert')).toHaveTextContent('The server cannot be reached.')
  })

  it('keeps the token after the browser is closed only when asked to', async () => {
    const user = renderApp('/login')
    await submitLogin(user, 'murat.kaya@itu.edu.tr')
    await screen.findByRole('heading', { name: 'Matches' })
    expect(localStorage.getItem('tacticlens.token')).toBeNull()

    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    await user.click(await screen.findByLabelText('Keep me signed in on this device'))
    await submitLogin(user, 'murat.kaya@itu.edu.tr')
    await screen.findByRole('heading', { name: 'Matches' })
    expect(localStorage.getItem('tacticlens.token')).not.toBeNull()
  })
})
