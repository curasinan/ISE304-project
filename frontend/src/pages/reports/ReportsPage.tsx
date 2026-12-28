import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useReports } from '../../api/reports'
import type { Membership, Season } from '../../api/types'
import { useTeam } from '../../auth/TeamContext'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { ReportGenerator } from './ReportGenerator'
import { ReportPreview } from './ReportPreview'
import { formatTime, TYPE_LABELS } from './reportText'

/** Screen UI-08: makes reports, lists them and shows one of them. */
export function ReportsPage() {
  const { membership, season } = useTeam()
  return membership && <TeamReports key={membership.team_id} membership={membership} season={season} />
}

function TeamReports({ membership, season }: { membership: Membership; season: Season | null }) {
  const { data: reports, error, refetch } = useReports(membership.team_id)
  const [params, setParams] = useSearchParams()
  const [startMatchId] = useState(params.get('match'))
  const selected = reports?.find((report) => report.report_id === params.get('report')) ?? reports?.[0]
  const isPlayer = membership.role === 'player'

  const open = (reportId: string) => setParams({ report: reportId }, { replace: true })

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-xl font-bold">Reports</h1>
        <p className="mt-1 text-sm text-muted">
          {isPlayer
            ? `Reports that the coach of ${membership.team_name} shared with the players.`
            : `Post-match and opponent scouting reports of ${membership.team_name}, built from the computed statistics.`}
        </p>
      </header>

      {!isPlayer && (
        <ReportGenerator
          membership={membership}
          season={season}
          startMatchId={startMatchId}
          onCreated={(report) => open(report.report_id)}
        />
      )}

      {error && <QueryError error={error} onRetry={refetch} />}
      {!reports && !error && <p className="text-sm text-muted">Loading…</p>}
      {reports?.length === 0 && (
        <p className="rounded-xl border border-line bg-white px-4 py-14 text-center text-sm text-muted">
          {isPlayer ? 'The coach has not shared a report yet.' : 'There are no reports yet. Generate the first one above.'}
        </p>
      )}
      {reports && selected && (
        <div className="grid items-start gap-4 md:grid-cols-[13rem_minmax(0,1fr)] xl:grid-cols-[17rem_minmax(0,1fr)]">
          <Card title={isPlayer ? 'Shared reports' : 'Generated reports'}>
            <ul className="space-y-2">
              {reports.map((report) => (
                <li key={report.report_id}>
                  <button
                    type="button"
                    aria-current={report === selected}
                    onClick={() => open(report.report_id)}
                    className={`w-full rounded-lg border px-3 py-2.5 text-left text-sm ${
                      report === selected ? 'border-brand-600 bg-brand-50' : 'border-line hover:bg-canvas'
                    }`}
                  >
                    <span className="block text-xs text-muted">{TYPE_LABELS[report.type]}</span>
                    <span className="block font-semibold">{report.title}</span>
                    <span className="block text-xs text-muted">
                      {formatTime(report.created_at)}
                      {report.author && ` · ${report.author}`}
                    </span>
                    {!isPlayer && report.shared_with_players && (
                      <span className="mt-1.5 inline-block rounded-full bg-brand-600 px-2 py-0.5 text-xs font-semibold text-white">
                        Shared with players
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </Card>
          <ReportPreview key={selected.report_id} summary={selected} isCoach={membership.role === 'coach'} />
        </div>
      )}
    </div>
  )
}
