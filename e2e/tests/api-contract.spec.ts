import { expect, test, type APIRequestContext, type APIResponse } from '@playwright/test'

// API contract tests for the endpoints that the web client expects (frontend/README.md, "API contract").
// They run against a real backend and are skipped while API_URL is not set, for example:
//   API_URL=http://localhost:8000 npx playwright test api-contract
// Every test creates its own account with a unique e-mail address, so the tests can run in any order
// and in parallel. Run them against a test database.
const API = process.env.API_URL ?? ''

test.skip(!API, 'Set API_URL (for example http://localhost:8000) to run the API contract tests.')

const VALID_PASSWORD = 'tacticlens1'

const uniqueEmail = () => `qa.${Date.now()}.${Math.random().toString(36).slice(2, 8)}@example.com`
const bearer = (token: string) => ({ Authorization: `Bearer ${token}` })

function register(request: APIRequestContext, email: string, password = VALID_PASSWORD) {
  return request.post(`${API}/api/auth/register`, { data: { name: 'QA Tester', email, password } })
}

function logIn(request: APIRequestContext, email: string, password = VALID_PASSWORD) {
  return request.post(`${API}/api/auth/token`, { form: { username: email, password } })
}

async function signedUpUser(request: APIRequestContext) {
  const email = uniqueEmail()
  expect((await register(request, email)).status()).toBe(201)
  const response = await logIn(request, email)
  expect(response.status()).toBe(200)
  const { access_token } = await response.json()
  return { email, token: access_token as string }
}

// The contract fixes the error body, not the exact status: JSON with code and message and, when one input
// is wrong, the field. The status has to be a client error.
async function expectClientError(response: APIResponse, field?: string) {
  expect(response.status()).toBeGreaterThanOrEqual(400)
  expect(response.status()).toBeLessThan(500)
  const body = await response.json()
  expect(typeof body.code).toBe('string')
  expect(typeof body.message).toBe('string')
  if (field) expect(body.field).toBe(field)
  return body
}

test.describe('UC-01 Register and log in (FR-01, FR-02)', () => {
  test('BB-06 main flow, steps 1-3: a valid registration creates the account', async ({ request }) => {
    const response = await register(request, uniqueEmail())
    expect(response.status()).toBe(201)
  })

  test('BB-07 error flow E1: a duplicate e-mail address is refused and names the e-mail field', async ({ request }) => {
    const email = uniqueEmail()
    expect((await register(request, email)).status()).toBe(201)
    await expectClientError(await register(request, email), 'email')
  })

  test('BB-08 error flow E1: an e-mail address with an invalid format is refused', async ({ request }) => {
    await expectClientError(await register(request, 'not-an-email'), 'email')
  })

  test('BB-09 error flow E1: a password with 7 characters is refused', async ({ request }) => {
    await expectClientError(await register(request, uniqueEmail(), 'abcdef1'), 'password')
  })

  test('BB-10 error flow E1: a password without a digit is refused', async ({ request }) => {
    await expectClientError(await register(request, uniqueEmail(), 'abcdefghij'), 'password')
  })

  test('BB-11 error flow E1: a password without a letter is refused', async ({ request }) => {
    await expectClientError(await register(request, uniqueEmail(), '12345678'), 'password')
  })

  test('BB-12 boundary: a password with exactly 8 characters, a letter and a digit is accepted', async ({ request }) => {
    const response = await register(request, uniqueEmail(), 'abcdefg1')
    expect(response.status()).toBe(201)
  })

  test('BB-13 main flow, step 5: valid credentials return a bearer access token', async ({ request }) => {
    const email = uniqueEmail()
    expect((await register(request, email)).status()).toBe(201)
    const response = await logIn(request, email)
    expect(response.status()).toBe(200)
    const body = await response.json()
    expect(body.token_type).toBe('bearer')
    expect(body.access_token).toBeTruthy()
  })

  test('BB-14 main flow, step 6: the token gives the new account, which has no team yet', async ({ request }) => {
    const { email, token } = await signedUpUser(request)
    const response = await request.get(`${API}/api/auth/me`, { headers: bearer(token) })
    expect(response.status()).toBe(200)
    const user = await response.json()
    expect(user.email).toBe(email)
    expect(user.is_admin).toBe(false)
    expect(user.memberships).toEqual([])
  })

  test('BB-15 error flow E2: a wrong password and an unknown e-mail get the same general refusal', async ({ request }) => {
    const { email } = await signedUpUser(request)
    const wrongPassword = await logIn(request, email, 'wrong-password1')
    const unknownEmail = await logIn(request, uniqueEmail())
    const first = await expectClientError(wrongPassword)
    const second = await expectClientError(unknownEmail)
    expect(unknownEmail.status()).toBe(wrongPassword.status())
    expect(second.code).toBe(first.code)
    expect(second.message).toBe(first.message)
    expect(first.field).toBeUndefined()
  })

  test('BB-16 FR-02: a request without a token is rejected with 401', async ({ request }) => {
    const response = await request.get(`${API}/api/auth/me`)
    expect(response.status()).toBe(401)
  })

  test('BB-17 FR-02: a request with an invalid token is rejected with 401', async ({ request }) => {
    const response = await request.get(`${API}/api/auth/me`, { headers: bearer('not-a-valid-token') })
    expect(response.status()).toBe(401)
  })
})

test.describe('UC-02 Reset a forgotten password (FR-03)', () => {
  test('BB-18 main flow, steps 1-3: a known e-mail address is accepted', async ({ request }) => {
    const { email } = await signedUpUser(request)
    const response = await request.post(`${API}/api/auth/forgot-password`, { data: { email } })
    expect(response.status()).toBe(202)
  })

  test('BB-19 alternative flow A1: an unknown e-mail address gets the same answer as a known one', async ({ request }) => {
    const { email } = await signedUpUser(request)
    const known = await request.post(`${API}/api/auth/forgot-password`, { data: { email } })
    const unknown = await request.post(`${API}/api/auth/forgot-password`, { data: { email: uniqueEmail() } })
    expect(unknown.status()).toBe(known.status())
    expect(await unknown.text()).toBe(await known.text())
  })

  test('BB-20 error flow E1: a reset link that does not exist is refused', async ({ request }) => {
    const response = await request.post(`${API}/api/auth/reset-password`, {
      data: { token: 'unknown-reset-token', password: VALID_PASSWORD },
    })
    await expectClientError(response)
  })
})

test.describe('UC-03 Create a team and invite members (FR-05)', () => {
  test('BB-21 main flow, steps 1-2: a registered user creates a team and becomes its coach', async ({ request }) => {
    const { token } = await signedUpUser(request)
    const response = await request.post(`${API}/api/teams`, {
      headers: bearer(token),
      data: { name: 'QA Team', season_label: '2026/27' },
    })
    expect(response.status()).toBe(201)
    const membership = await response.json()
    expect(membership.team_name).toBe('QA Team')
    expect(membership.role).toBe('coach')
    expect(membership.seasons.map((season: { label: string }) => season.label)).toContain('2026/27')
  })

  test('BB-22 post-condition: the new team is listed in the memberships of the user', async ({ request }) => {
    const { token } = await signedUpUser(request)
    await request.post(`${API}/api/teams`, {
      headers: bearer(token),
      data: { name: 'QA Team', season_label: '2026/27' },
    })
    const me = await (await request.get(`${API}/api/auth/me`, { headers: bearer(token) })).json()
    expect(me.memberships).toHaveLength(1)
    expect(me.memberships[0].team_name).toBe('QA Team')
    expect(me.memberships[0].role).toBe('coach')
  })

  test('BB-23 FR-04: creating a team without a token is rejected with 401', async ({ request }) => {
    const response = await request.post(`${API}/api/teams`, { data: { name: 'QA Team', season_label: '2026/27' } })
    expect(response.status()).toBe(401)
  })

  test('BB-24 error flow E2: looking up an invitation that does not exist is refused', async ({ request }) => {
    const response = await request.get(`${API}/api/invitations/unknown-invitation-token`)
    await expectClientError(response)
  })

  test('BB-25 FR-04: accepting an invitation without a token is rejected with 401', async ({ request }) => {
    const response = await request.post(`${API}/api/invitations/unknown-invitation-token/accept`)
    expect(response.status()).toBe(401)
  })

  test('BB-26 error flow E2: accepting an invitation that does not exist is refused', async ({ request }) => {
    const { token } = await signedUpUser(request)
    const response = await request.post(`${API}/api/invitations/unknown-invitation-token/accept`, {
      headers: bearer(token),
    })
    await expectClientError(response)
  })
})
