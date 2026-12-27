import type { ReportSections, ReportType } from '../../api/types'

export const TYPE_LABELS: Record<ReportType, string> = {
  post_match: 'Post-match report',
  scouting: 'Opponent scouting report',
}

/** Date and time of the user, for example 2026-12-07 09:02. */
export const formatTime = (value: string) =>
  new Date(value).toLocaleString('sv-SE', { dateStyle: 'short', timeStyle: 'short' })

/** For example "54% – 46%" for two teams, or "54%" for one. */
export function formatValues({ id, unit, values }: ReportSections['key_metrics'][number]) {
  return values
    .map((value) => (value === null ? 'n/a' : `${id === 'xg' ? value.toFixed(2) : value}${unit}`))
    .join(' – ')
}
