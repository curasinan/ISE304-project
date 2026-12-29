import { http, HttpResponse } from 'msw'
import type { Role, Season, TeamInvitation, TeamMember, TeamMembers } from '../api/types'
import { validateEmail } from '../auth/validation'
import { db, inDays, saveDb } from './db'
import { currentUser, fail, unauthorized } from './handlers'
import { checkTeam as checkAnalyst } from './imports'
import { MATCHES } from './matches'
import { createPlayerSeasons } from './passes'

/** Stand-in for the member API of the backend (backend/app/routers/teams.py), with the same rules and error codes. */

type StoredInvitation = (typeof db.invitations)[number]

/** The membership of the user, or the error for a user who is not in the team or is not a coach of it. */
function checkTeam(request: Request, teamId: unknown, coachOnly = true) {
  const user = currentUser(request)
  if (!user) return { error: unauthorized() }
  const membership = user.memberships.find((m) => m.team_id === teamId)
  if (!membership) return { error: fail(404, 'team_not_found', 'This team does not exist.') }
  if (coachOnly && membership.role !== 'coach') {
    return { error: fail(403, 'forbidden', 'Your role does not include this.') }
  }
  return { membership }
}

const membershipsOf = (teamId: unknown) =>
  db.users.flatMap((user) =>
    user.memberships.filter((m) => m.team_id === teamId).map((membership) => ({ user, membership })),
  )

const isLastCoach = (teamId: unknown, role: Role) =>
  role === 'coach' && membershipsOf(teamId).filter(({ membership }) => membership.role === 'coach').length === 1

const lastCoach = () => fail(409, 'last_coach', 'A team needs at least one coach.')
const memberNotFound = () => fail(404, 'member_not_found', 'This member does not exist.')

// The mock API has no ID beside the token of the link.
const toInvitation = ({ token, email, role, status, expires_at }: StoredInvitation): TeamInvitation => ({
  invitation_id: token,
  email,
  role,
  status: status === 'expired' ? 'expired' : 'pending',
  expires_at: expires_at ?? inDays(7),
})

const isOpen = (invitation: StoredInvitation, teamId: unknown) =>
  invitation.team_id === teamId && invitation.status !== 'accepted'

export const teamHandlers = [
  http.post('*/api/teams/:teamId/seasons', async ({ request, params }) => {
    const { membership, error } = checkTeam(request, params.teamId)
    if (error) return error
    const label = ((await request.json()) as { label: string }).label.trim()
    if (membership.seasons.some((season) => season.label === label)) {
      return fail(409, 'season_exists', 'The team has this season already.', 'label')
    }
    const season: Season = { season_id: crypto.randomUUID(), label }
    for (const { membership: m } of membershipsOf(params.teamId)) m.seasons = [...m.seasons, season]
    saveDb()
    return HttpResponse.json(season, { status: 201 })
  }),

  http.get('*/api/teams/:teamId/seasons/:seasonId/players', ({ request, params }) => {
    const { season_label, error } = checkAnalyst(request, params.teamId, params.seasonId)
    if (error) return error
    const matches = MATCHES.filter((m) => m.team_id === params.teamId && m.season_id === params.seasonId)
    return HttpResponse.json({
      season_id: params.seasonId,
      label: season_label,
      matches: matches.length,
      players: createPlayerSeasons(matches),
    })
  }),

  http.get('*/api/teams/:teamId/members', ({ request, params }) => {
    const { membership, error } = checkTeam(request, params.teamId, false)
    if (error) return error
    const body: TeamMembers = {
      members: membershipsOf(params.teamId).map(
        ({ user: { user_id, name, email }, membership: { membership_id, role, linked_player_id } }): TeamMember => ({
          membership_id,
          user_id,
          name,
          email,
          role,
          linked_player_id,
        }),
      ),
      invitations:
        membership.role === 'coach' ? db.invitations.filter((i) => isOpen(i, params.teamId)).map(toInvitation) : [],
    }
    return HttpResponse.json(body)
  }),

  http.post('*/api/teams/:teamId/invitations', async ({ request, params }) => {
    const { membership, error } = checkTeam(request, params.teamId)
    if (error) return error
    const { email: address, role } = (await request.json()) as { email: string; role: Role }
    const email = address.trim().toLowerCase()
    if (validateEmail(email)) return fail(422, 'invalid_email', 'Enter a valid e-mail address.', 'email')
    if (membershipsOf(params.teamId).some(({ user }) => user.email.toLowerCase() === email)) {
      return fail(409, 'already_member', 'This person is already in the team.', 'email')
    }
    const invitation: StoredInvitation = {
      token: crypto.randomUUID(),
      email,
      team_id: membership.team_id,
      team_name: membership.team_name,
      role,
      status: 'pending',
      expires_at: inDays(7),
    }
    db.invitations = [...db.invitations.filter((i) => !isOpen(i, params.teamId) || i.email !== email), invitation]
    saveDb()
    // The mock API sends no e-mail, so the link is printed for the developer.
    console.info(`[mock e-mail] Invitation link: ${location.origin}/invitations/${invitation.token}`)
    return HttpResponse.json(toInvitation(invitation), { status: 201 })
  }),

  http.delete('*/api/teams/:teamId/invitations/:invitationId', ({ request, params }) => {
    const { error } = checkTeam(request, params.teamId)
    if (error) return error
    const invitation = db.invitations.find((i) => isOpen(i, params.teamId) && i.token === params.invitationId)
    if (!invitation) return fail(404, 'invitation_not_found', 'This invitation is not open any more.')
    db.invitations = db.invitations.filter((i) => i !== invitation)
    saveDb()
    return new HttpResponse(null, { status: 204 })
  }),

  http.patch('*/api/teams/:teamId/members/:membershipId', async ({ request, params }) => {
    const { error } = checkTeam(request, params.teamId)
    if (error) return error
    const member = membershipsOf(params.teamId).find((m) => m.membership.membership_id === params.membershipId)
    if (!member) return memberNotFound()
    const { membership } = member
    const { role, linked_player_id } = (await request.json()) as Partial<Pick<TeamMember, 'role' | 'linked_player_id'>>
    if (role && role !== membership.role) {
      if (isLastCoach(params.teamId, membership.role)) return lastCoach()
      membership.role = role
      membership.linked_player_id = null
    }
    if (linked_player_id !== undefined) {
      const library = MATCHES.filter((match) => match.team_id === params.teamId).flatMap(({ detail }) => detail.players)
      if (linked_player_id && !library.some((player) => player.player_id === linked_player_id)) {
        return fail(404, 'player_not_found', 'This player is not in the match data of the team.', 'linked_player_id')
      }
      membership.linked_player_id = linked_player_id
    }
    saveDb()
    return HttpResponse.json(membership)
  }),

  http.delete('*/api/teams/:teamId/members/:membershipId', ({ request, params }) => {
    const { error } = checkTeam(request, params.teamId)
    if (error) return error
    const member = membershipsOf(params.teamId).find((m) => m.membership.membership_id === params.membershipId)
    if (!member) return memberNotFound()
    if (isLastCoach(params.teamId, member.membership.role)) return lastCoach()
    member.user.memberships = member.user.memberships.filter((m) => m !== member.membership)
    saveDb()
    return new HttpResponse(null, { status: 204 })
  }),
]
