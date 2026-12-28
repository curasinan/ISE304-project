import { Link } from 'react-router-dom'
import { useMatchMetrics } from '../../api/matches'
import { useTeam } from '../../auth/TeamContext'
import { Alert } from '../../components/ui/Alert'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { PlayerSummary } from './PlayerSummary'
import { TeamMetrics } from './TeamMetrics'
import { useOpenMatch } from './useOpenMatch'

/** The first tab of a match (UI-04). */
export function OverviewPage() {
  const { membership } = useTeam()
  return membership?.role === 'player' ? <OwnSummary isLinked={membership.linked_player_id !== null} /> : <Metrics />
}

function Metrics() {
  const match = useOpenMatch()
  const { data: metrics, error, refetch } = useMatchMetrics(match.match_id)

  if (error) return <QueryError error={error} onRetry={refetch} />
  if (!metrics) return <p className="text-sm text-muted">Loading…</p>

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <TeamMetrics match={match} metrics={metrics} />
      <PlayerSummary key={match.match_id} match={match} metrics={metrics} />
    </div>
  )
}

/** A player may see only the own values (UC-06 A2), and the API does not give them yet. */
function OwnSummary({ isLinked }: { isLinked: boolean }) {
  return (
    <Card title="Your summary">
      <Alert tone="info">
        {isLinked
          ? 'Your own statistics of a match are not available yet.'
          : 'Your coach has to link your account to a player of the match data first.'}
      </Alert>
      <p className="mt-3 text-sm">
        <Link to="/reports" className="font-semibold text-brand-700 hover:underline">
          Open the shared reports
        </Link>
      </p>
    </Card>
  )
}
