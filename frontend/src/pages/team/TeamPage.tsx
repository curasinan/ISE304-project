import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMatches } from '../../api/matches'
import { useTeamMembers } from '../../api/teams'
import type { Membership, Season } from '../../api/types'
import { useTeam } from '../../auth/TeamContext'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { InviteForm } from './InviteForm'
import { MembersTable, type Result } from './MembersTable'
import { NewSeasonForm } from './NewSeasonForm'

/** Screen UI-02: the members of the team, their roles and the invitations. */
export function TeamPage() {
  const { membership, season } = useTeam()
  return membership && <Team key={membership.team_id} membership={membership} season={season} />
}

const count = (number: number, word: string) => `${number} ${word}${number === 1 ? '' : 's'}`

function Team({ membership, season }: { membership: Membership; season: Season | null }) {
  const { team_id, team_name, role } = membership
  const { data, error, refetch } = useTeamMembers(team_id)
  const navigate = useNavigate()
  const [isAddingSeason, setIsAddingSeason] = useState(false)
  const [result, setResult] = useState<Result | null>(null)
  const isCoach = role === 'coach'
  const pending = data?.invitations.filter((invitation) => invitation.status === 'pending').length ?? 0

  const facts = [
    season && `Season ${season.label}`,
    data && count(data.members.length, 'member'),
    pending > 0 && count(pending, 'pending invitation'),
  ]

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">{team_name}</h1>
          <p className="mt-1 text-sm text-muted">{facts.filter(Boolean).join(' · ')}</p>
        </div>
        {isCoach && (
          <div className="flex gap-3">
            <Button variant="secondary" onClick={() => setIsAddingSeason(true)}>
              New season
            </Button>
            <Button variant="secondary" onClick={() => navigate('/teams/new')}>
              Create team
            </Button>
          </div>
        )}
      </header>

      {isAddingSeason && <NewSeasonForm membership={membership} onClose={() => setIsAddingSeason(false)} />}

      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="min-w-0">
          {error && <QueryError error={error} onRetry={refetch} />}
          {!data && !error && <p className="text-sm text-muted">Loading…</p>}
          {data && <MembersTable membership={membership} data={data} result={result} onResult={setResult} />}
        </div>
        <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-1">
          {isCoach && (
            <InviteForm
              teamId={team_id}
              onSent={(email) => setResult({ tone: 'success', text: `The invitation to ${email} was sent.` })}
            />
          )}
          <TeamSummary membership={membership} season={season} />
        </div>
      </div>
    </div>
  )
}

function TeamSummary({ membership, season }: { membership: Membership; season: Season | null }) {
  const { data: matches, isError } = useMatches(season?.season_id)
  return (
    <Card title="Team summary">
      <dl className="space-y-2 text-sm">
        <div className="flex justify-between gap-3">
          <dt className="text-muted">Seasons</dt>
          <dd className="text-right">
            {membership.seasons.map(({ season_id, label }, index) => (
              <span key={season_id}>
                {index > 0 && ', '}
                <span className={season_id === season?.season_id ? 'font-semibold' : undefined}>{label}</span>
              </span>
            ))}
          </dd>
        </div>
        {season && (
          <div className="flex justify-between gap-3">
            <dt className="text-muted">Matches in {season.label}</dt>
            <dd>{matches?.length ?? (isError ? 'not available' : '…')}</dd>
          </div>
        )}
      </dl>
    </Card>
  )
}
