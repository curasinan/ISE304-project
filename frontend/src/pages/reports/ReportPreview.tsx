import { Download } from 'lucide-react'
import { useState } from 'react'
import { toApiError } from '../../api/client'
import { useMatch } from '../../api/matches'
import { downloadReport, useDeleteReport, useReport, useShareReport } from '../../api/reports'
import type { ReportSummary } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { QueryError } from '../../components/ui/QueryError'
import { SampleBadge } from '../matches/SampleBadge'
import { ReportSectionsView } from './ReportSectionsView'
import { formatTime, TYPE_LABELS } from './reportText'

/** Marks a report about invented matches, also when the backend has them as demo data. */
function MatchSampleBadge({ matchId }: { matchId: string }) {
  const { data: match } = useMatch(matchId)
  return match ? <SampleBadge source={match.source} /> : null
}

/** One report with its actions; only a coach shares and deletes it (FR-31). */
export function ReportPreview({ summary, isCoach }: { summary: ReportSummary; isCoach: boolean }) {
  const { report_id, type, title, author, created_at, shared_with_players } = summary
  const { data: report, error: loadError, refetch } = useReport(report_id)
  const shareReport = useShareReport()
  const deleteReport = useDeleteReport()
  const [isDownloading, setIsDownloading] = useState(false)
  const [isDeleting, setIsDeleting] = useState(false)
  const [error, setError] = useState('')

  async function attempt(action: () => Promise<unknown>, problem: string) {
    setError('')
    try {
      await action()
    } catch (cause) {
      setError(`${problem} ${toApiError(cause).message}`)
    }
  }

  async function download() {
    setIsDownloading(true)
    await attempt(() => downloadReport(report_id), 'The PDF could not be downloaded.')
    setIsDownloading(false)
  }

  async function remove() {
    await attempt(() => deleteReport.mutateAsync(report_id), 'The report could not be deleted.')
    setIsDeleting(false)
  }

  return (
    <article className="rounded-xl border border-line bg-white p-4 lg:p-5">
      <header className="mb-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="text-lg font-bold">
              {TYPE_LABELS[type]}: {title}
            </h2>
            {report?.match_ids[0] && <MatchSampleBadge matchId={report.match_ids[0]} />}
          </div>
          <p className="mt-0.5 text-sm text-muted">
            Generated {formatTime(created_at)}
            {author && ` by ${author}`}
            {report && report.match_ids.length > 1 && ` · ${report.match_ids.length} matches`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {isCoach && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                role="switch"
                checked={shared_with_players}
                disabled={shareReport.isPending}
                onChange={(event) => {
                  const shared = event.target.checked
                  attempt(
                    () => shareReport.mutateAsync({ reportId: report_id, shared }),
                    'The sharing could not be changed.',
                  )
                }}
                className="size-4 accent-brand-600"
              />
              Shared with players
            </label>
          )}
          <Button className="flex items-center gap-2 py-2" disabled={isDownloading} onClick={download}>
            <Download size={16} aria-hidden />
            {isDownloading ? 'Downloading…' : 'Download PDF'}
          </Button>
          {isCoach && (
            <Button variant="secondary" className="py-2" onClick={() => setIsDeleting(true)}>
              Delete
            </Button>
          )}
        </div>
      </header>

      {isDeleting && (
        <div
          role="group"
          aria-label="Confirm the deletion"
          className="mb-5 flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm"
        >
          <span className="mr-auto">
            Delete this report?{shared_with_players && ' The players can no longer read it either.'} This cannot be undone.
          </span>
          <span className="flex gap-3">
            <Button autoFocus variant="secondary" className="py-2" onClick={() => setIsDeleting(false)}>
              Cancel
            </Button>
            <Button className="py-2" disabled={deleteReport.isPending} onClick={remove}>
              Delete report
            </Button>
          </span>
        </div>
      )}
      {error && (
        <div className="mb-5">
          <Alert tone="error">{error}</Alert>
        </div>
      )}
      {loadError && <QueryError error={loadError} onRetry={refetch} />}
      {!report && !loadError && <p className="text-sm text-muted">Loading…</p>}
      {report && <ReportSectionsView sections={report.sections} />}
    </article>
  )
}
