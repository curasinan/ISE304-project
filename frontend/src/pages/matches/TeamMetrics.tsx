import type { MatchDetail, MatchMetrics } from '../../api/types'
import { Card } from '../../components/ui/Card'
import { formatMetric, METRICS, splitShare } from './metrics'

const TEAM_METRICS = METRICS.filter(({ id, playerOnly }) => !playerOnly && id !== 'passes')

/** The two shares of a value; grey when they cannot be told. */
function SplitBar({ share }: { share: number | null }) {
  if (share === null) return <span aria-hidden className="mt-1 block h-1.5 rounded-full bg-line" />
  return (
    <span aria-hidden className="mt-1 flex h-1.5 gap-0.5 overflow-hidden rounded-full">
      {share > 0 && <span className="bg-brand-600" style={{ width: `${share}%` }} />}
      {share < 100 && <span className="flex-1 bg-away" />}
    </span>
  )
}

/** Every metric of FR-10, FR-11 and FR-16 with the values of both teams (UI-04). */
export function TeamMetrics({ match, metrics }: { match: MatchDetail; metrics: MatchMetrics }) {
  const { home, away } = metrics.teams
  return (
    <Card title="Team metrics">
      <table aria-label="Team metrics" className="w-full text-sm">
        <thead>
          <tr className="align-bottom text-xs text-muted">
            <th scope="col" className="w-24 pb-1 text-left font-normal">
              {match.home_team}
            </th>
            <td />
            <th scope="col" className="w-24 pb-1 text-right font-normal">
              {match.away_team}
            </th>
          </tr>
        </thead>
        <tbody>
          {TEAM_METRICS.map((metric) => (
            <tr key={metric.id} className="border-t border-line">
              <td className="py-2 font-semibold tabular-nums">{formatMetric(metric, home[metric.id])}</td>
              <th scope="row" className="py-2 text-center text-xs font-normal text-muted">
                {metric.label}
                <SplitBar share={splitShare(home[metric.id], away[metric.id])} />
              </th>
              <td className="py-2 text-right font-semibold tabular-nums">{formatMetric(metric, away[metric.id])}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-xs leading-relaxed text-muted">
        Possession: share of all passes. PPDA: passes of the opponent for each defensive action, lower = more intensive
        pressing. Field tilt: share of the passes in the attacking third.
      </p>
    </Card>
  )
}
