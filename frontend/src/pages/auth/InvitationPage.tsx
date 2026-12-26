import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { acceptInvitation, fetchInvitation } from '../../api/auth'
import { toApiError } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { useTeam } from '../../auth/TeamContext'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { AuthHeading } from './AuthHeading'
import { RegisterForm } from './RegisterForm'

export function InvitationPage() {
  const { token = '' } = useParams()
  const { user, refreshUser } = useAuth()
  const { select } = useTeam()
  const navigate = useNavigate()
  const [error, setError] = useState('')
  const [accepting, setAccepting] = useState(false)
  const invitation = useQuery({ queryKey: ['invitation', token], queryFn: () => fetchInvitation(token) })

  if (invitation.isPending) return <p className="text-sm text-muted">Loading the invitation…</p>
  if (invitation.isError) {
    return (
      <>
        <AuthHeading title="Invitation">This invitation cannot be opened.</AuthHeading>
        <Alert tone="error">{toApiError(invitation.error).message}</Alert>
        <Link to="/" className="mt-6 inline-block text-sm font-semibold text-brand-600 hover:underline">
          Go to TacticLens
        </Link>
      </>
    )
  }

  const { email, team_name, role } = invitation.data

  async function handleAccept() {
    setError('')
    setAccepting(true)
    try {
      const known = new Set(user?.memberships.map((m) => m.membership_id))
      await acceptInvitation(token)
      const updated = await refreshUser()
      const joined = updated.memberships.find((m) => !known.has(m.membership_id))
      const season = joined?.seasons.at(-1)
      if (joined && season) select(joined.team_id, season.season_id)
      navigate('/team', { replace: true })
    } catch (cause) {
      setError(toApiError(cause).message)
      setAccepting(false)
    }
  }

  return (
    <>
      <AuthHeading title={`Join ${team_name}`}>
        You are invited as {role === 'analyst' ? 'an' : 'a'} {role}.
      </AuthHeading>
      {user ? (
        <div className="space-y-4">
          {error && <Alert tone="error">{error}</Alert>}
          <p className="text-sm">You are signed in as {user.email}.</p>
          <Button className="w-full" disabled={accepting} onClick={handleAccept}>
            Accept invitation
          </Button>
        </div>
      ) : (
        <>
          <RegisterForm invitation={{ token, email }} from="/team" />
          <p className="mt-6 text-sm text-muted">
            Already have an account?{' '}
            <Link
              to="/login"
              state={{ from: `/invitations/${token}`, email }}
              className="font-semibold text-brand-600 hover:underline"
            >
              Sign in to accept
            </Link>
          </p>
        </>
      )}
    </>
  )
}
