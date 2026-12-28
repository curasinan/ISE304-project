import { useState } from 'react'
import { toApiError } from '../../api/client'
import {
  useCancelInvitation,
  useChangeMember,
  useInvite,
  useLibraryPlayers,
  useRemoveMember,
} from '../../api/teams'
import type { Membership, Role, TeamInvitation, TeamMember, TeamMembers } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { Alert } from '../../components/ui/Alert'
import { Card } from '../../components/ui/Card'
import { Confirm } from '../../components/ui/Confirm'
import { LinkedPlayer } from './LinkedPlayer'
import { ROLE_COLORS, ROLES } from './roles'

export interface Result {
  tone: 'success' | 'error'
  text: string
}

interface MembersTableProps {
  membership: Membership
  data: TeamMembers
  result: Result | null
  onResult: (result: Result | null) => void
}

const formatDate = (value: string) => new Date(value).toLocaleDateString('sv-SE')

/** The members and the open invitations of a team; only a coach changes them (UC-03). */
export function MembersTable({ membership, data, result, onResult }: MembersTableProps) {
  const { members, invitations } = data
  const { team_id, team_name, role: ownRole, seasons } = membership
  const { user: me } = useAuth()
  const changeMember = useChangeMember(team_id)
  const removeMember = useRemoveMember(team_id)
  const invite = useInvite(team_id)
  const cancelInvitation = useCancelInvitation(team_id)
  const [removing, setRemoving] = useState<TeamMember | null>(null)

  const isCoach = ownRole === 'coach'
  const playerAccounts = members.filter((member) => member.role === 'player')
  const library = useLibraryPlayers(seasons, playerAccounts.length > 0)
  const unlinked = playerAccounts.filter((member) => !member.linked_player_id)
  const isSaving = [changeMember, removeMember, invite, cancelInvitation].some((mutation) => mutation.isPending)

  async function save(action: () => Promise<unknown>, done: string) {
    onResult(null)
    try {
      await action()
      onResult({ tone: 'success', text: done })
    } catch (cause) {
      onResult({ tone: 'error', text: toApiError(cause).message })
    }
  }

  const changeRole = ({ membership_id, name }: TeamMember, role: Role) =>
    save(() => changeMember.mutateAsync({ membershipId: membership_id, role }), `${name} is now ${role}.`)

  const link = ({ membership_id, name }: TeamMember, player: { player_id: string; name: string } | null) =>
    save(
      () => changeMember.mutateAsync({ membershipId: membership_id, linked_player_id: player?.player_id ?? null }),
      player ? `${name} is linked to ${player.name}.` : `${name} is no longer linked to a player.`,
    )

  async function remove({ membership_id, name }: TeamMember) {
    await save(() => removeMember.mutateAsync(membership_id), `${name} is no longer in the team.`)
    setRemoving(null)
  }

  const sendAgain = ({ email, role }: TeamInvitation) =>
    save(() => invite.mutateAsync({ email, role }), `A new invitation was sent to ${email}.`)

  const cancel = ({ invitation_id, email }: TeamInvitation) =>
    save(
      () => cancelInvitation.mutateAsync(invitation_id),
      `The invitation of ${email} is cancelled. Its link no longer works.`,
    )

  return (
    <Card
      title="Members"
      action={
        !isCoach && <span className="text-xs text-muted">Only a coach can invite, change roles and link players.</span>
      }
    >
      {result && (
        <div className="mb-3">
          <Alert tone={result.tone}>{result.text}</Alert>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-muted">
            <tr>
              <th className="py-2 pr-3 font-semibold">Name</th>
              <th className="px-3 py-2 font-semibold">Role</th>
              <th className="px-3 py-2 font-semibold">Linked player</th>
              {isCoach && <th className="py-2 pl-3 font-semibold">Actions</th>}
            </tr>
          </thead>
          {members.map((member) => {
            const { membership_id, user_id, name, email, role } = member
            const isOwn = user_id === me?.user_id
            return (
              <tbody key={membership_id} className="border-t border-line">
                <tr>
                  <th scope="row" className="py-3 pr-3 font-semibold">
                    {name}
                    {isOwn && <span className="font-normal text-muted"> (you)</span>}
                    <span className="block text-xs font-normal text-muted">{email}</span>
                  </th>
                  <td className="px-3 py-3">
                    {isCoach && !isOwn ? (
                      <select
                        aria-label={`Role of ${name}`}
                        value={role}
                        disabled={isSaving}
                        onChange={(event) => changeRole(member, event.target.value as Role)}
                        className="rounded-lg border border-line bg-white px-2 py-1 capitalize"
                      >
                        {ROLES.map((value) => (
                          <option key={value}>{value}</option>
                        ))}
                      </select>
                    ) : (
                      <RoleLabel role={role} />
                    )}
                  </td>
                  <td className="px-3 py-3">
                    <LinkedPlayer
                      member={member}
                      players={library.data}
                      teamName={team_name}
                      disabled={isSaving}
                      onLink={isCoach ? (player) => link(member, player) : undefined}
                    />
                  </td>
                  {isCoach && (
                    <td className="py-3 pl-3">
                      {!isOwn && (
                        <ActionButton
                          label="Remove"
                          name={name}
                          disabled={isSaving}
                          onClick={() => {
                            onResult(null)
                            setRemoving(member)
                          }}
                        />
                      )}
                    </td>
                  )}
                </tr>
                {removing?.membership_id === membership_id && (
                  <tr>
                    <td colSpan={4} className="pb-4">
                      <Confirm
                        label="Confirm the removal"
                        action="Remove member"
                        disabled={isSaving}
                        onCancel={() => setRemoving(null)}
                        onConfirm={() => remove(member)}
                      >
                        Remove {name} from {team_name}? {name} can no longer see the matches and reports of the team.
                      </Confirm>
                    </td>
                  </tr>
                )}
              </tbody>
            )
          })}
          {invitations.length > 0 && (
            <tbody className="border-t border-line">
              {invitations.map((invitation) => {
                const { invitation_id, email, role, status, expires_at } = invitation
                const isExpired = status === 'expired'
                return (
                  <tr key={invitation_id} className="border-b border-line last:border-0">
                    <th scope="row" className="py-3 pr-3 font-normal">
                      {email}
                      <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
                        <span
                          className={`rounded-full px-2.5 py-1 font-semibold ${
                            isExpired ? 'bg-canvas' : 'bg-amber-50 text-amber-900'
                          }`}
                        >
                          {isExpired ? 'Expired' : 'Invitation pending'}
                        </span>
                        {isExpired ? 'since' : 'until'} {formatDate(expires_at)}
                      </span>
                    </th>
                    <td className="px-3 py-3">
                      <RoleLabel role={role} />
                    </td>
                    <td className="px-3 py-3 text-muted">—</td>
                    <td className="py-3 pl-3">
                      <span className="flex flex-col items-start gap-1.5">
                        {isExpired && (
                          <ActionButton
                            label="Send again"
                            name={email}
                            disabled={isSaving}
                            onClick={() => sendAgain(invitation)}
                          />
                        )}
                        <ActionButton
                          label="Cancel"
                          name={email}
                          disabled={isSaving}
                          onClick={() => cancel(invitation)}
                        />
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          )}
        </table>
      </div>
      {library.error && (
        <div className="mt-3">
          <Alert tone="error">
            The players of the matches could not be loaded. {toApiError(library.error).message}{' '}
            <button type="button" onClick={() => library.refetch()} className="font-semibold underline">
              Try again
            </button>
          </Alert>
        </div>
      )}
      {isCoach && unlinked.length > 0 && (
        <div className="mt-3">
          <Alert tone="info">
            Not linked to a player of the match data yet: {unlinked.map((member) => member.name).join(', ')}. The link
            says which statistics belong to a player account.
          </Alert>
        </div>
      )}
    </Card>
  )
}

function RoleLabel({ role }: { role: Role }) {
  return (
    <span className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${ROLE_COLORS[role]}`}>{role}</span>
  )
}

interface ActionButtonProps {
  label: string
  name: string
  disabled: boolean
  onClick: () => void
}

function ActionButton({ label, name, disabled, onClick }: ActionButtonProps) {
  return (
    <button
      type="button"
      aria-label={`${label}: ${name}`}
      disabled={disabled}
      onClick={onClick}
      className="font-semibold whitespace-nowrap text-brand-700 underline underline-offset-2 disabled:opacity-60"
    >
      {label}
    </button>
  )
}
