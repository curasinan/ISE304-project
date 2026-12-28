import { http, HttpResponse } from 'msw'
import type { CreateTeamRequest, Membership, RegisterRequest, Role, Side } from '../api/types'
import { validateEmail, validatePassword } from '../auth/validation'
import { db, membershipFor, saveDb } from './db'
import { createHeatmap, MATCHES } from './matches'
import { createMetrics, createPassNetwork } from './passes'

const TOKEN_PREFIX = 'mock-token-'

export function fail(status: number, code: string, message: string, field?: string) {
  return HttpResponse.json({ code, message, field }, { status })
}

export const unauthorized = () => fail(401, 'invalid_token', 'Sign in to continue.')

export function currentUser(request: Request) {
  const token = request.headers.get('Authorization')?.replace('Bearer ', '') ?? ''
  if (!token.startsWith(TOKEN_PREFIX)) return undefined
  // A deactivated user has no session any more (UC-15 step 4).
  return db.users.find((user) => user.user_id === token.slice(TOKEN_PREFIX.length) && !user.is_deactivated)
}

function findByEmail(email: string) {
  return db.users.find((user) => user.email.toLowerCase() === email.toLowerCase())
}

/** The match, or the error for a user who may not see it. */
function findMatch(request: Request, matchId: unknown, roles: Role[]) {
  const user = currentUser(request)
  if (!user) return { error: unauthorized() }
  const match = MATCHES.find((m) => m.detail.match_id === matchId)
  const membership = user.memberships.find((m) => m.team_id === match?.team_id)
  if (!match || !membership) return { error: fail(404, 'match_not_found', 'This match does not exist.') }
  if (!roles.includes(membership.role)) {
    return { error: fail(403, 'forbidden', 'Your role does not include this view.') }
  }
  return { match }
}

export const handlers = [
  http.post('*/api/auth/token', async ({ request }) => {
    const form = new URLSearchParams(await request.text())
    const user = findByEmail(form.get('username') ?? '')
    if (!user || user.password !== form.get('password')) {
      return fail(401, 'invalid_credentials', 'The e-mail address or the password is not correct. Please try again.')
    }
    if (user.is_deactivated) {
      return fail(403, 'account_deactivated', 'This account is deactivated. Ask the administrator of the platform.')
    }
    return HttpResponse.json({ access_token: TOKEN_PREFIX + user.user_id, token_type: 'bearer' })
  }),

  http.post('*/api/auth/register', async ({ request }) => {
    const { name, email, password, invitation_token } = (await request.json()) as RegisterRequest
    if (validateEmail(email)) return fail(422, 'invalid_email', 'Enter a valid e-mail address.', 'email')
    if (validatePassword(password)) {
      return fail(422, 'invalid_password', 'The password does not meet the rule below.', 'password')
    }
    if (findByEmail(email)) {
      return fail(409, 'email_in_use', 'An account with this e-mail address already exists.', 'email')
    }
    const memberships: Membership[] = []
    if (invitation_token) {
      const invitation = db.invitations.find((i) => i.token === invitation_token && i.status === 'pending')
      if (!invitation) return fail(410, 'invitation_expired', 'This invitation is no longer valid.')
      invitation.status = 'accepted'
      memberships.push(membershipFor(invitation))
    }
    db.users.push({ user_id: crypto.randomUUID(), name, email, password, is_admin: false, memberships })
    saveDb()
    return new HttpResponse(null, { status: 201 })
  }),

  http.get('*/api/auth/me', ({ request }) => {
    const user = currentUser(request)
    if (!user) return unauthorized()
    const { password: _password, is_deactivated: _deactivated, ...body } = user
    return HttpResponse.json(body)
  }),

  http.post('*/api/auth/forgot-password', async ({ request }) => {
    const { email } = (await request.json()) as { email: string }
    const user = findByEmail(email)
    if (user) {
      const token = crypto.randomUUID()
      db.resetTokens.push({ token, user_id: user.user_id, used: false })
      saveDb()
      // The mock API sends no e-mail, so the link is printed for the developer.
      console.info(`[mock e-mail] Reset link: ${location.origin}/reset-password/${token}`)
    }
    return new HttpResponse(null, { status: 202 })
  }),

  http.post('*/api/auth/reset-password', async ({ request }) => {
    const { token, password } = (await request.json()) as { token: string; password: string }
    const reset = db.resetTokens.find((r) => r.token === token && !r.used)
    const user = db.users.find((u) => u.user_id === reset?.user_id)
    if (!reset || !user) {
      return fail(410, 'invalid_reset_link', 'This reset link has expired or was already used.')
    }
    if (validatePassword(password)) {
      return fail(422, 'invalid_password', 'The password does not meet the rule below.', 'password')
    }
    reset.used = true
    user.password = password
    saveDb()
    return new HttpResponse(null, { status: 204 })
  }),

  http.get('*/api/invitations/:token', ({ params }) => {
    const invitation = db.invitations.find((i) => i.token === params.token)
    if (invitation?.status !== 'pending') {
      return fail(410, 'invitation_expired', 'This invitation link has expired. Ask the coach to send a new one.')
    }
    const { email, team_name, role } = invitation
    return HttpResponse.json({ email, team_name, role })
  }),

  http.post('*/api/invitations/:token/accept', ({ request, params }) => {
    const user = currentUser(request)
    if (!user) return unauthorized()
    const invitation = db.invitations.find((i) => i.token === params.token && i.status === 'pending')
    if (!invitation) return fail(410, 'invitation_expired', 'This invitation is no longer valid.')
    if (invitation.email !== user.email) {
      return fail(403, 'wrong_account', `This invitation was sent to ${invitation.email}. Sign in with that account.`)
    }
    invitation.status = 'accepted'
    user.memberships.push(membershipFor(invitation))
    saveDb()
    return new HttpResponse(null, { status: 204 })
  }),

  http.post('*/api/teams', async ({ request }) => {
    const user = currentUser(request)
    if (!user) return unauthorized()
    const { name, season_label } = (await request.json()) as CreateTeamRequest
    const membership: Membership = {
      membership_id: crypto.randomUUID(),
      team_id: crypto.randomUUID(),
      team_name: name,
      role: 'coach',
      linked_player_id: null,
      seasons: [{ season_id: crypto.randomUUID(), label: season_label }],
    }
    user.memberships.push(membership)
    saveDb()
    return HttpResponse.json(membership, { status: 201 })
  }),

  http.get('*/api/matches', ({ request }) => {
    const user = currentUser(request)
    if (!user) return unauthorized()
    const seasonId = new URL(request.url).searchParams.get('season_id')
    const teamIds = user.memberships.map((m) => m.team_id)
    const matches = MATCHES.filter((m) => m.season_id === seasonId && teamIds.includes(m.team_id)).sort((a, b) =>
      b.detail.match_date.localeCompare(a.detail.match_date),
    )
    return HttpResponse.json(matches.map(({ detail: { players: _players, periods: _periods, season_label: _season, ...summary } }) => summary))
  }),

  http.get('*/api/matches/:matchId', ({ request, params }) => {
    const { match, error } = findMatch(request, params.matchId, ['coach', 'analyst', 'player'])
    return error ?? HttpResponse.json(match.detail)
  }),

  http.get('*/api/matches/:matchId/shots', ({ request, params }) => {
    const { match, error } = findMatch(request, params.matchId, ['coach', 'analyst'])
    return error ?? HttpResponse.json(match.shots)
  }),

  http.get('*/api/matches/:matchId/heatmap', ({ request, params }) => {
    const { match, error } = findMatch(request, params.matchId, ['coach', 'analyst'])
    if (error) return error
    const query = new URL(request.url).searchParams
    return HttpResponse.json(
      createHeatmap(match, {
        side: query.get('side') as Side,
        player_id: query.get('player_id') ?? undefined,
        period: Number(query.get('period')) || undefined,
      }),
    )
  }),

  http.get('*/api/matches/:matchId/pass-network', ({ request, params }) => {
    const { match, error } = findMatch(request, params.matchId, ['coach', 'analyst'])
    if (error) return error
    const query = new URL(request.url).searchParams
    return HttpResponse.json(
      createPassNetwork(match, {
        side: query.get('side') as Side,
        period: Number(query.get('period')) || undefined,
        until_substitution: query.get('until_substitution') === 'true',
      }),
    )
  }),

  http.get('*/api/matches/:matchId/metrics', ({ request, params }) => {
    const { match, error } = findMatch(request, params.matchId, ['coach', 'analyst'])
    return error ?? HttpResponse.json(createMetrics(match))
  }),
]
