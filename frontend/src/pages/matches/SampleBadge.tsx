import type { MatchSource } from '../../api/types'

/** Marks matches that are invented for development. */
export function SampleBadge({ source }: { source: MatchSource }) {
  if (source !== 'sample') return null
  return (
    <span className="rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-900">Sample data</span>
  )
}
