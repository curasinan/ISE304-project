import { useState, type FormEvent } from 'react'
import { useSetQuota } from '../../api/admin'
import { toApiError } from '../../api/client'
import type { TeamUsage } from '../../api/types'
import { formatUsd, parseQuota } from './format'

interface QuotaCellProps {
  team: TeamUsage
  onSaved: (team: TeamUsage, quota: number) => void
}

/** The monthly quota of a team; "Edit" turns it into a field (UC-14 step 3). */
export function QuotaCell({ team, onSaved }: QuotaCellProps) {
  const [draft, setDraft] = useState<string | null>(null)
  const [error, setError] = useState('')
  const setQuota = useSetQuota()
  const errorId = `quota-error-${team.team_id}`

  function close() {
    setDraft(null)
    setError('')
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const quota = parseQuota(draft ?? '')
    if (quota === undefined) {
      setError('Enter an amount of 0 or more, such as 15.00.')
      return
    }
    try {
      await setQuota.mutateAsync({ teamId: team.team_id, monthly_quota_usd: quota })
      close()
      onSaved(team, quota)
    } catch (cause) {
      setError(toApiError(cause).message)
    }
  }

  if (draft === null) {
    return (
      <span className="flex items-center justify-between gap-2">
        <span className="tabular-nums">{formatUsd(team.monthly_quota_usd)}</span>
        <button
          type="button"
          aria-label={`Edit the quota of ${team.name}`}
          onClick={() => setDraft(team.monthly_quota_usd.toFixed(2))}
          className="font-semibold text-brand-700 underline underline-offset-2"
        >
          Edit
        </button>
      </span>
    )
  }
  return (
    <form noValidate onSubmit={handleSubmit} onKeyDown={(event) => event.key === 'Escape' && close()}>
      <span className="flex items-center gap-1.5">
        $
        <input
          autoFocus
          inputMode="decimal"
          aria-label={`Monthly quota of ${team.name} in US dollars`}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? errorId : undefined}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          className={`w-20 rounded-lg border bg-white px-2 py-1.5 tabular-nums outline-none focus:ring-2 focus:ring-brand-400/40 ${
            error ? 'border-red-500' : 'border-line focus:border-brand-600'
          }`}
        />
        <button
          type="submit"
          disabled={setQuota.isPending}
          className="rounded-lg bg-brand-600 px-2.5 py-1.5 font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
        >
          Save
        </button>
        <button type="button" onClick={close} className="px-1 text-muted underline underline-offset-2">
          Cancel
        </button>
      </span>
      {error && (
        <span id={errorId} role="alert" className="mt-1 block text-xs text-red-700">
          {error}
        </span>
      )}
    </form>
  )
}
