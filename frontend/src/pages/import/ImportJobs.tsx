import { Link } from 'react-router-dom'
import { isActive, useImportJobs, useRetryImport } from '../../api/imports'
import type { ImportJob } from '../../api/types'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { formatTime } from '../reports/reportText'
import { ImportError } from './ImportError'
import { SOURCE_LABELS } from './target'

const STATUS = {
  queued: { label: 'Queued', color: 'bg-slate-100 text-slate-700' },
  running: { label: 'Running', color: 'bg-blue-100 text-blue-900' },
  succeeded: { label: 'Succeeded', color: 'bg-brand-50 text-brand-700' },
  failed: { label: 'Failed', color: 'bg-red-100 text-red-900' },
}

/** The last imports of the team and what became of them (FR-08). */
export function ImportJobs({ teamId }: { teamId: string }) {
  const { data: jobs, error, refetch } = useImportJobs(teamId)
  return (
    <Card title="Import jobs">
      {error && <QueryError error={error} onRetry={refetch} />}
      {!jobs && !error && <p className="text-sm text-muted">Loading…</p>}
      {jobs?.length === 0 && <p className="text-sm text-muted">Nothing was imported yet.</p>}
      <ul aria-label="Import jobs" className="divide-y divide-line">
        {jobs?.map((job) => (
          <Job key={job.job_id} job={job} />
        ))}
      </ul>
    </Card>
  )
}

function explain({ status, attempts, max_attempts, error_message, match_id }: ImportJob) {
  if (status === 'running') return `Attempt ${attempts} of ${max_attempts}`
  if (status === 'queued') return error_message ? `Trying again soon: ${error_message}` : 'Waiting for a free worker'
  if (status === 'failed') return error_message
  return match_id ? null : 'The match was deleted.'
}

function Job({ job }: { job: ImportJob }) {
  const retry = useRetryImport()
  const { label, color } = STATUS[job.status]
  const details = [SOURCE_LABELS[job.source], job.requested_by, formatTime(job.created_at)]

  return (
    <li className="space-y-1 py-3 text-sm first:pt-0 last:pb-0">
      <div className="flex items-start justify-between gap-3">
        <span className="min-w-0 font-semibold break-words">{job.title}</span>
        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${color}`}>{label}</span>
      </div>
      <p className="text-xs text-muted">{details.filter(Boolean).join(' · ')}</p>
      <p className="text-xs text-muted">{explain(job)}</p>
      {job.status === 'running' && (
        <div role="progressbar" aria-label={`Import of ${job.title}`} className="h-1 overflow-hidden rounded-full bg-line">
          <div className="h-full w-1/3 animate-slide rounded-full bg-blue-600 motion-reduce:w-full motion-reduce:animate-none" />
        </div>
      )}
      {job.match_id && (
        <Link
          to={`/matches/${encodeURIComponent(job.match_id)}`}
          aria-label={`Open match: ${job.title}`}
          className="font-semibold text-brand-700 hover:underline"
        >
          Open match →
        </Link>
      )}
      {job.can_retry && (
        <button
          type="button"
          aria-label={`Retry import: ${job.title}`}
          disabled={retry.isPending}
          onClick={() => retry.mutate(job.job_id)}
          className="font-semibold text-brand-700 hover:underline disabled:opacity-60"
        >
          Retry import
        </button>
      )}
      {retry.error && !isActive(job) && <ImportError error={retry.error} />}
    </li>
  )
}
