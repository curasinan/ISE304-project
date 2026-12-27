import { useState } from 'react'
import { useAdminUsers, useUpdateRole, useUpdateUser } from '../../api/admin'
import { toApiError } from '../../api/client'
import type { AdminMembership, AdminUser, Role } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { matchesSearch } from './format'
import { SearchField } from './SearchField'

const ROLES: Role[] = ['coach', 'analyst', 'player']

/** A change that the administrator has to confirm first. */
interface Change {
  user: AdminUser
  values: { is_admin?: boolean; is_active?: boolean }
  question: string
  button: string
  done: string
}

const adminChange = (user: AdminUser, isOwn: boolean): Change =>
  user.is_admin
    ? {
        user,
        values: { is_admin: false },
        question: isOwn
          ? 'Remove your own administrator role? You then lose access to this panel.'
          : `Remove the administrator role of ${user.name}?`,
        button: 'Remove role',
        done: `${user.name} is no longer an administrator.`,
      }
    : {
        user,
        values: { is_admin: true },
        question:
          `Make ${user.name} an administrator? Administrators manage all users, teams and quotas.` +
          // An administrator cannot open the pages of a team (auth/guards.tsx).
          (user.memberships.length > 0 ? ` ${user.name} then loses access to the pages of the team.` : ''),
        button: 'Make administrator',
        done: `${user.name} is now an administrator.`,
      }

const statusChange = (user: AdminUser): Change =>
  user.is_active
    ? {
        user,
        values: { is_active: false },
        question: `Deactivate ${user.name}? The user is signed out and cannot sign in any more.`,
        button: 'Deactivate',
        done: `The account of ${user.name} is deactivated.`,
      }
    : {
        user,
        values: { is_active: true },
        question: `Activate ${user.name}? The user can sign in again.`,
        button: 'Activate',
        done: `The account of ${user.name} is active again.`,
      }

/** The users of the platform, their roles and their status (UC-15). */
export function UsersPage() {
  const { user: me, refreshUser } = useAuth()
  const { data: users, error, refetch } = useAdminUsers()
  const updateUser = useUpdateUser()
  const updateRole = useUpdateRole()
  const [search, setSearch] = useState('')
  const [change, setChange] = useState<Change | null>(null)
  const [result, setResult] = useState<{ tone: 'success' | 'error'; text: string } | null>(null)
  const isSaving = updateUser.isPending || updateRole.isPending

  const found = users?.filter(({ name, email, memberships }) =>
    matchesSearch(search, [name, email, ...memberships.map((m) => m.team_name)]),
  )

  function askFor(next: Change) {
    setChange(next)
    setResult(null)
  }

  async function save(action: () => Promise<unknown>, done: string) {
    try {
      await action()
      setResult({ tone: 'success', text: done })
    } catch (cause) {
      setResult({ tone: 'error', text: toApiError(cause).message })
    }
  }

  async function confirm({ user, values, done }: Change) {
    await save(() => updateUser.mutateAsync({ userId: user.user_id, ...values }), done)
    setChange(null)
    // The rights of this session may have changed.
    if (user.user_id === me?.user_id) await refreshUser().catch(() => {})
  }

  const changeRole = (user: AdminUser, { membership_id, team_name }: AdminMembership, role: Role) =>
    save(
      () => updateRole.mutateAsync({ membershipId: membership_id, role }),
      `${user.name} is now ${role} of ${team_name}.`,
    )

  if (error) return <QueryError error={error} onRetry={refetch} />
  if (!users || !found) return <p className="text-sm text-muted">Loading…</p>

  return (
    <Card
      title={`Users (${users.length})`}
      action={<SearchField label="Search name, e-mail or team" value={search} onChange={setSearch} />}
    >
      {result && (
        <div className="mb-3">
          <Alert tone={result.tone}>{result.text}</Alert>
        </div>
      )}
      {found.length === 0 && <p className="py-8 text-center text-sm text-muted">No user matches the search.</p>}
      {found.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-muted">
              <tr>
                <th className="py-2 pr-3 font-semibold">User</th>
                <th className="px-3 py-2 font-semibold">Team and role</th>
                <th className="px-3 py-2 font-semibold">Status</th>
                <th className="py-2 pl-3 font-semibold">Actions</th>
              </tr>
            </thead>
            {found.map((user) => {
              const isOwn = user.user_id === me?.user_id
              return (
                <tbody key={user.user_id} className="border-t border-line align-top">
                  <tr>
                    <th scope="row" className="py-3 pr-3 font-semibold">
                      {user.name}
                      {isOwn && <span className="font-normal text-muted"> (you)</span>}
                      <span className="block text-xs font-normal text-muted">{user.email}</span>
                    </th>
                    <td className="space-y-2 px-3 py-3">
                      {user.is_admin && (
                        <span className="block w-fit rounded-full bg-brand-50 px-2.5 py-1 text-xs font-semibold text-brand-700">
                          Administrator
                        </span>
                      )}
                      {user.memberships.map((membership) => (
                        <span key={membership.membership_id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                          <span className="min-w-36">{membership.team_name}</span>
                          <select
                            aria-label={`Role of ${user.name} in ${membership.team_name}`}
                            value={membership.role}
                            disabled={isSaving}
                            onChange={(event) => changeRole(user, membership, event.target.value as Role)}
                            className="rounded-lg border border-line bg-white px-2 py-1 capitalize"
                          >
                            {ROLES.map((role) => (
                              <option key={role}>{role}</option>
                            ))}
                          </select>
                        </span>
                      ))}
                      {!user.is_admin && user.memberships.length === 0 && <span className="text-muted">No team</span>}
                    </td>
                    <td className="px-3 py-3">
                      <span
                        className={`rounded-full px-2.5 py-1 text-xs font-semibold ${
                          user.is_active ? 'bg-brand-50 text-brand-700' : 'bg-canvas text-muted'
                        }`}
                      >
                        {user.is_active ? 'Active' : 'Deactivated'}
                      </span>
                    </td>
                    <td className="py-3 pl-3">
                      <span className="flex flex-col items-start gap-1.5">
                        {!isOwn && (
                          <ActionButton
                            label={user.is_active ? 'Deactivate' : 'Activate'}
                            name={user.name}
                            onClick={() => askFor(statusChange(user))}
                          />
                        )}
                        {(user.is_active || user.is_admin) && (
                          <ActionButton
                            label={user.is_admin ? 'Remove administrator' : 'Make administrator'}
                            name={user.name}
                            onClick={() => askFor(adminChange(user, isOwn))}
                          />
                        )}
                      </span>
                    </td>
                  </tr>
                  {change?.user.user_id === user.user_id && (
                    <tr>
                      <td colSpan={4} className="pb-4">
                        <div
                          role="group"
                          aria-label="Confirm the change"
                          className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3"
                        >
                          <span className="mr-auto">{change.question}</span>
                          <span className="flex gap-3">
                            <Button autoFocus variant="secondary" className="py-2" onClick={() => setChange(null)}>
                              Cancel
                            </Button>
                            <Button className="py-2" disabled={isSaving} onClick={() => confirm(change)}>
                              {change.button}
                            </Button>
                          </span>
                        </div>
                      </td>
                    </tr>
                  )}
                </tbody>
              )
            })}
          </table>
        </div>
      )}
    </Card>
  )
}

function ActionButton({ label, name, onClick }: { label: string; name: string; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-label={`${label}: ${name}`}
      onClick={onClick}
      className="font-semibold whitespace-nowrap text-brand-700 underline underline-offset-2"
    >
      {label}
    </button>
  )
}
