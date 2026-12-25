import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { App } from '../App'
import { AppProviders } from '../AppProviders'
import { saveToken } from '../auth/tokenStorage'
import { SAMPLE_PASSWORD } from '../mocks/db'

/** Renders the whole app at `path`, optionally with a user who is already signed in. */
export function renderApp(path: string, { as }: { as?: string } = {}) {
  if (as) saveToken(`mock-token-${as}`, false)
  render(
    <MemoryRouter initialEntries={[path]}>
      <AppProviders>
        <App />
      </AppProviders>
    </MemoryRouter>,
  )
  return userEvent.setup()
}

export async function submitLogin(
  user: ReturnType<typeof userEvent.setup>,
  email: string,
  password: string = SAMPLE_PASSWORD,
) {
  const emailField = await screen.findByLabelText('E-mail address')
  await user.clear(emailField)
  await user.type(emailField, email)
  await user.type(screen.getByLabelText('Password'), password)
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
}
