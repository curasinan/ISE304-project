import type { Role, User } from '../api/types'

/** Who may open a page: a role in the selected team, or the platform administrator. */
export type Access = Role | 'admin'

/** The start page of a user after sign-in. */
export function startPage(user: User) {
  if (user.is_admin) return '/admin'
  return user.memberships.length > 0 ? '/matches' : '/teams/new'
}
