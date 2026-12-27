import { Link } from 'react-router-dom'
import type { UsedStat } from '../../api/types'

/** The statistics that have a view of their own. */
const VIEWS: Record<string, string> = {
  shots: 'shots',
  shots_on_target: 'shots',
  goals: 'shots',
  xg: 'shots',
}

const withUnit = ({ value, unit }: UsedStat) => (unit && unit !== '%' ? `${value} ${unit}` : `${value}${unit}`)

/** What an answer is based on (FR-25). The values are shown exactly as they are in the answer. */
export function StatisticsTable({ stats, matchLabel }: { stats: UsedStat[]; matchLabel: string }) {
  return (
    <div className="mt-3 overflow-x-auto rounded-lg border border-line">
      <table className="w-full text-left text-sm">
        <caption className="border-b border-line bg-canvas px-3 py-2 text-left text-xs font-bold">Statistics used</caption>
        <thead className="text-xs text-muted">
          <tr>
            <th className="px-3 py-2 font-semibold">Statistic</th>
            <th className="px-3 py-2 font-semibold">Team or player</th>
            <th className="px-3 py-2 text-right font-semibold">Value</th>
            <th className="px-3 py-2 font-semibold">Match</th>
          </tr>
        </thead>
        <tbody>
          {stats.map((stat, index) => (
            <tr key={index} className="border-t border-line">
              <th scope="row" className="px-3 py-2 font-normal">
                {VIEWS[stat.id] ? (
                  <Link
                    to={`/matches/${encodeURIComponent(stat.match_id)}/${VIEWS[stat.id]}`}
                    className="font-semibold text-brand-700 underline underline-offset-2"
                  >
                    {stat.name}
                  </Link>
                ) : (
                  stat.name
                )}
              </th>
              <td className="px-3 py-2">
                {stat.player && stat.team ? `${stat.player} (${stat.team})` : (stat.player ?? stat.team ?? '–')}
              </td>
              <td className="px-3 py-2 text-right font-semibold tabular-nums">{withUnit(stat)}</td>
              <td className="px-3 py-2 text-muted">{matchLabel}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
