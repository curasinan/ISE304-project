import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useMatches } from '../../api/matches'
import { useTeam } from '../../auth/TeamContext'
import { QueryError } from '../../components/ui/QueryError'
import { SampleBadge } from './SampleBadge'
import { TeamDot } from './TeamDot'

export function MatchesPage() {
  const { membership, season } = useTeam()
  const { data: matches, error, refetch } = useMatches(season?.season_id)

  return (
    <>
      <h1 className="mb-4 text-xl font-bold">Matches</h1>
      {error && <QueryError error={error} onRetry={refetch} />}
      {!matches && !error && <p className="text-sm text-muted">Loading…</p>}
      {matches?.length === 0 && (
        <p className="rounded-xl border border-dashed border-line bg-white py-16 text-center text-sm text-muted">
          There are no matches in this season yet.
          {membership?.role !== 'player' && (
            <>
              {' '}
              <Link to="/import" className="font-semibold text-brand-700 hover:underline">
                Import a match
              </Link>
            </>
          )}
        </p>
      )}
      <ul className="space-y-3">
        {matches?.map((match) => (
          <li key={match.match_id}>
            <Link
              to={`/matches/${match.match_id}`}
              className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-line bg-white px-5 py-4 hover:border-brand-600"
            >
              <span className="w-24 text-sm text-muted">{match.match_date}</span>
              <span className="flex items-center gap-2.5 font-semibold">
                <TeamDot side="home" />
                {match.home_team}
                <span className="text-lg font-bold tabular-nums">
                  {match.home_score} – {match.away_score}
                </span>
                {match.away_team}
                <TeamDot side="away" />
              </span>
              <span className="ml-auto flex items-center gap-3">
                <SampleBadge source={match.source} />
                <ChevronRight size={18} aria-hidden className="text-muted" />
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  )
}
