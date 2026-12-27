import { Files, Sparkles } from 'lucide-react'
import { Link, NavLink, Navigate, Outlet, useParams } from 'react-router-dom'
import { useMatch } from '../../api/matches'
import { useTeam } from '../../auth/TeamContext'
import { QueryError } from '../../components/ui/QueryError'
import { SampleBadge } from './SampleBadge'
import { TeamDot } from './TeamDot'

const TABS = [
  { path: 'overview', label: 'Overview', playerAccess: true },
  { path: 'shots', label: 'Shots & xG', playerAccess: false },
  { path: 'heatmaps', label: 'Heatmaps', playerAccess: false },
  { path: 'passing', label: 'Passing', playerAccess: false },
  { path: 'compare', label: 'Compare', playerAccess: false },
]

const ACTION =
  'flex items-center gap-2 rounded-lg border border-line bg-white px-3 py-2 text-sm font-semibold hover:bg-canvas'

/** The header and the tabs of one match; the tab pages read the match with `useOpenMatch`. */
export function MatchLayout() {
  const { matchId = '' } = useParams()
  const { membership } = useTeam()
  const { data: match, error, refetch } = useMatch(matchId)

  if (error) return <QueryError error={error} onRetry={refetch} />
  if (!match) return <p className="text-sm text-muted">Loading…</p>

  const tabs = TABS.filter((tab) => tab.playerAccess || membership?.role !== 'player')

  return (
    <>
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <h1 className="flex flex-wrap items-center gap-x-3 text-lg font-bold">
          <TeamDot side="home" />
          {match.home_team}
          <span className="px-1 text-2xl tabular-nums">
            {match.home_score} – {match.away_score}
          </span>
          {match.away_team}
          <TeamDot side="away" />
        </h1>
        <span className="text-sm text-muted">
          {match.match_date} · {match.season_label}
        </span>
        <SampleBadge source={match.source} />
        <div className="ml-auto flex flex-wrap gap-2">
          {membership?.role === 'coach' && (
            <Link to={`/reports?match=${encodeURIComponent(match.match_id)}`} className={ACTION}>
              <Files size={16} aria-hidden className="text-brand-600" />
              Generate report
            </Link>
          )}
          {membership?.role !== 'player' && (
            <Link to={`/analyst?match=${encodeURIComponent(match.match_id)}`} className={ACTION}>
              <Sparkles size={16} aria-hidden className="text-brand-600" />
              Ask the AI analyst
            </Link>
          )}
        </div>
      </header>
      <nav aria-label="Match" className="mt-3 mb-4 flex overflow-x-auto border-b border-line text-sm">
        {tabs.map(({ path, label }) => (
          <NavLink
            key={path}
            to={path}
            className={({ isActive }) =>
              `border-b-2 px-4 py-2.5 whitespace-nowrap ${
                isActive
                  ? 'border-brand-600 font-semibold text-brand-700'
                  : 'border-transparent text-muted hover:text-ink'
              }`
            }
          >
            {label}
          </NavLink>
        ))}
        <span className="px-4 py-2.5 whitespace-nowrap text-muted/60">
          Replay ({match.has_tracking ? 'not available yet' : 'no tracking data'})
        </span>
      </nav>
      <Outlet context={match} />
    </>
  )
}

/** Opens the first tab that has content for the role. */
export function MatchStart() {
  const { membership } = useTeam()
  return <Navigate to={membership?.role === 'player' ? 'overview' : 'shots'} replace />
}
