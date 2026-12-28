import { act, screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'
import { api } from './api/client'
import { server } from './mocks/server'
import { renderApp, submitLogin } from './test/renderApp'

async function menuLabels() {
  const menu = await screen.findByRole('navigation', { name: 'Main', hidden: true })
  return within(menu)
    .queryAllByRole('link', { hidden: true })
    .map((link) => link.textContent)
}

describe('access by role (FR-04)', () => {
  const everything = ['Team', 'Matches', 'Import', 'AI analyst', 'Reports', 'Scouting']

  it.each([
    ['user-murat', everything],
    ['user-selin', everything],
    ['user-can', ['Team', 'Matches', 'Reports']],
    ['user-deniz', ['Admin panel']],
    ['user-elif', []],
  ])('shows %s only the allowed menu items', async (as, labels) => {
    renderApp('/', { as })
    expect(await menuLabels()).toEqual(labels)
  })

  it.each([
    ['user-can', '/import'],
    ['user-murat', '/admin'],
    ['user-deniz', '/matches'],
  ])('refuses %s the page %s', async (as, path) => {
    renderApp(path, { as })
    expect(await screen.findByRole('heading', { name: /do not have access/ })).toBeInTheDocument()
  })

  it('sends a user without a team to the team form', async () => {
    renderApp('/matches', { as: 'user-elif' })
    expect(await screen.findByRole('heading', { name: 'Create a team' })).toBeInTheDocument()
  })
})

describe('session', () => {
  it('returns to the requested page after sign-in', async () => {
    const user = renderApp('/reports')
    await submitLogin(user, 'murat.kaya@itu.edu.tr')
    expect(await screen.findByRole('heading', { name: 'Reports' })).toBeInTheDocument()
  })

  it('asks to sign in again when the token expires and keeps the page (UC-01 E3)', async () => {
    const user = renderApp('/scouting', { as: 'user-murat' })
    await screen.findByRole('heading', { name: 'Scouting' })
    server.use(http.get('*/api/auth/me', () => new HttpResponse(null, { status: 401 }), { once: true }))
    await act(() => api.get('/auth/me').catch(() => {}))

    expect(await screen.findByText(/Your session has expired/)).toBeInTheDocument()
    await submitLogin(user, 'murat.kaya@itu.edu.tr')
    expect(await screen.findByRole('heading', { name: 'Scouting' })).toBeInTheDocument()
  })

  it('does not carry the page over to the next user after signing out', async () => {
    const user = renderApp('/import', { as: 'user-murat' })
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    await submitLogin(user, 'can.aydin@itu.edu.tr')
    expect(await screen.findByRole('heading', { name: 'Matches' })).toBeInTheDocument()
  })

  it('offers to try again when the server is down at start', async () => {
    server.use(http.get('*/api/auth/me', () => HttpResponse.error()))
    renderApp('/matches', { as: 'user-murat' })
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(sessionStorage.getItem('tacticlens.token')).not.toBeNull()
  })
})

describe('layout', () => {
  it('switches the season', async () => {
    const user = renderApp('/matches', { as: 'user-murat' })
    const selector = await screen.findByLabelText('Team and season')
    expect(selector).toHaveDisplayValue('ITU Football · 2026/27')
    await user.selectOptions(selector, 'ITU Football · 2025/26')
    expect(selector).toHaveDisplayValue('ITU Football · 2025/26')
  })

  it('opens the menu on a tablet and closes it after a choice', async () => {
    const user = renderApp('/matches', { as: 'user-murat' })
    const button = await screen.findByRole('button', { name: 'Open menu' })
    await user.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    await user.click(screen.getByRole('link', { name: 'Reports' }))
    expect(await screen.findByRole('heading', { name: 'Reports' })).toBeInTheDocument()
    expect(button).toHaveAttribute('aria-expanded', 'false')
  })

  it('names the data sources and shows the logo of StatsBomb (NFR-17)', async () => {
    renderApp('/matches', { as: 'user-murat' })
    expect(await screen.findByText(/StatsBomb Open Data, Metrica Sports, IDSSE/)).toBeInTheDocument()
    expect(screen.getByAltText('StatsBomb')).toBeInTheDocument()
  })

  it('has a page for unknown addresses', async () => {
    renderApp('/unknown')
    expect(await screen.findByRole('heading', { name: 'Page not found' })).toBeInTheDocument()
  })
})
