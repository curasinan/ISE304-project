import { http, HttpResponse } from 'msw'
import type { AdminUser, PlatformUsage, Role, TeamUsage } from '../api/types'
import { db, saveDb, type MockUser } from './db'
import { currentUser, fail, unauthorized } from './handlers'
import { MATCHES } from './matches'

/** Invented figures of the current month; members and coaches come from the sample accounts. */
const FIGURES: Record<string, Pick<TeamUsage, 'matches' | 'storage_bytes' | 'requests' | 'tokens' | 'cost_usd'>> = {
  'team-anadolu': { matches: 36, storage_bytes: 820e6, requests: 312, tokens: 2_840_000, cost_usd: 18.7 },
  'team-bogazici': { matches: 19, storage_bytes: 540e6, requests: 158, tokens: 1_430_000, cost_usd: 9.4 },
  'team-ankara': { matches: 8, storage_bytes: 260e6, requests: 104, tokens: 955_000, cost_usd: 6.3 },
  'team-ege': { matches: 12, storage_bytes: 300e6, requests: 55, tokens: 486_000, cost_usd: 3.2 },
  'team-itu': {
    matches: MATCHES.filter((match) => match.team_id === 'team-itu').length,
    storage_bytes: 75e6,
    requests: 52,
    tokens: 471_000,
    cost_usd: 3.1,
  },
}
const NEW_TEAM = { matches: 0, storage_bytes: 0, requests: 0, tokens: 0, cost_usd: 0 }

/** Use of the current month and of the months before it, compared with the figures above. */
const SHARE_BY_AGE = [1, 0.8, 0.5, 0.2]

const DEFAULT_QUOTA_USD = 5
const MONTHLY_BUDGET_USD = 100

function refuse(request: Request) {
  const user = currentUser(request)
  if (!user) return unauthorized()
  return user.is_admin ? undefined : fail(403, 'forbidden', 'Only an administrator can open the admin panel.')
}

function monthsAgo(month: string) {
  const [year, number] = month.split('-').map(Number)
  const now = new Date()
  return (now.getUTCFullYear() - year) * 12 + now.getUTCMonth() + 1 - number
}

const toAdminUser = ({ user_id, name, email, is_admin, is_deactivated, memberships }: MockUser): AdminUser => ({
  user_id,
  name,
  email,
  is_admin,
  is_active: !is_deactivated,
  memberships: memberships.map(({ membership_id, team_id, team_name, role }) => ({
    membership_id,
    team_id,
    team_name,
    role,
  })),
})

function teamUsage(month: string): TeamUsage[] {
  const share = SHARE_BY_AGE[monthsAgo(month)] ?? 0
  const names = new Map(db.users.flatMap((user) => user.memberships.map((m) => [m.team_id, m.team_name] as const)))
  return [...names].map(([team_id, name]) => {
    const members = db.users.filter((user) => user.memberships.some((m) => m.team_id === team_id))
    const { matches, storage_bytes, requests, tokens, cost_usd } = FIGURES[team_id] ?? NEW_TEAM
    return {
      team_id,
      name,
      coaches: members
        .filter((user) => user.memberships.some((m) => m.team_id === team_id && m.role === 'coach'))
        .map((user) => ({ name: user.name, email: user.email })),
      members: members.length,
      matches,
      storage_bytes,
      requests: Math.round(requests * share),
      tokens: Math.round(tokens * share),
      cost_usd: Math.round(cost_usd * share * 100) / 100,
      monthly_quota_usd: db.quotas[team_id] ?? DEFAULT_QUOTA_USD,
    }
  })
}

export const adminHandlers = [
  http.get('*/api/admin/users', ({ request }) => refuse(request) ?? HttpResponse.json(db.users.map(toAdminUser))),

  http.patch('*/api/admin/users/:userId', async ({ request, params }) => {
    const refused = refuse(request)
    if (refused) return refused
    const user = db.users.find((u) => u.user_id === params.userId)
    if (!user) return fail(404, 'user_not_found', 'This user does not exist.')
    const { is_admin = user.is_admin, is_active = !user.is_deactivated } = (await request.json()) as Partial<AdminUser>

    if (!is_active && user === currentUser(request)) {
      return fail(409, 'own_account', 'You cannot deactivate your own account.')
    }
    const otherAdmins = db.users.filter((u) => u !== user && u.is_admin && !u.is_deactivated)
    if (user.is_admin && !(is_admin && is_active) && otherAdmins.length === 0) {
      return fail(409, 'last_administrator', 'This is the last administrator, so the role cannot be removed.')
    }
    user.is_admin = is_admin
    user.is_deactivated = !is_active
    saveDb()
    return new HttpResponse(null, { status: 204 })
  }),

  http.patch('*/api/admin/memberships/:membershipId', async ({ request, params }) => {
    const refused = refuse(request)
    if (refused) return refused
    const membership = db.users.flatMap((u) => u.memberships).find((m) => m.membership_id === params.membershipId)
    if (!membership) return fail(404, 'membership_not_found', 'This user is no longer in the team.')
    membership.role = ((await request.json()) as { role: Role }).role
    saveDb()
    return new HttpResponse(null, { status: 204 })
  }),

  http.get('*/api/admin/usage', ({ request }) => {
    const refused = refuse(request)
    if (refused) return refused
    const body: PlatformUsage = {
      active_users: db.users.filter((user) => !user.is_deactivated).length,
      monthly_budget_usd: MONTHLY_BUDGET_USD,
      teams: teamUsage(new URL(request.url).searchParams.get('month') ?? ''),
    }
    return HttpResponse.json(body)
  }),

  http.put('*/api/admin/teams/:teamId/quota', async ({ request, params }) => {
    const refused = refuse(request)
    if (refused) return refused
    const { monthly_quota_usd } = (await request.json()) as { monthly_quota_usd: unknown }
    if (typeof monthly_quota_usd !== 'number' || !(monthly_quota_usd >= 0)) {
      return fail(422, 'invalid_quota', 'Enter an amount of 0 or more.', 'monthly_quota_usd')
    }
    db.quotas[String(params.teamId)] = monthly_quota_usd
    saveDb()
    return new HttpResponse(null, { status: 204 })
  }),
]
