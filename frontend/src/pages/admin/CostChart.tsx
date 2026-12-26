import type { TeamUsage } from '../../api/types'
import { formatUsd } from './format'

const BAR_COLOR = '#2a78d6'

/** AI cost per team, highest first (FR-42). The same values are in the table. */
export function CostChart({ teams }: { teams: TeamUsage[] }) {
  const sorted = teams.toSorted((a, b) => b.cost_usd - a.cost_usd)
  const max = Math.max(...teams.map((team) => team.cost_usd))

  if (!(max > 0)) return <p className="text-sm text-muted">No AI cost in this month.</p>
  return (
    <ul className="space-y-3 text-sm">
      {sorted.map(({ team_id, name, cost_usd, requests }) => (
        <li key={team_id} title={`${name}: ${formatUsd(cost_usd)}, ${requests} requests`}>
          <span className="flex justify-between gap-3">
            <span>{name}</span>
            <span className="tabular-nums">{formatUsd(cost_usd)}</span>
          </span>
          <span
            aria-hidden
            className="mt-1 block h-2.5 rounded-r"
            style={{ width: `${(cost_usd / max) * 100}%`, backgroundColor: BAR_COLOR }}
          />
        </li>
      ))}
    </ul>
  )
}
