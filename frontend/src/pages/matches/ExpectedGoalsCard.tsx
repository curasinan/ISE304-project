import type { MatchDetail, Shot, Side } from '../../api/types'
import { Card } from '../../components/ui/Card'
import { filterShots, periodLabel, teamName, totalsOf, type ShotFilter, type ShotTotals } from './shots'

const SIDES: Side[] = ['home', 'away']
const formatXg = ({ xg }: ShotTotals) => (xg === null ? '–' : xg.toFixed(2))

/** The totals of both teams for the chosen filter, and the xG of every period. */
export function ExpectedGoalsCard({ match, shots, filter }: { match: MatchDetail; shots: Shot[]; filter: ShotFilter }) {
  const isShown = (side: Side) => !filter.side || filter.side === side
  const totals = (side: Side, period?: number) => totalsOf(filterShots(shots, { ...filter, side, period }))

  function row(label: string, format: (totals: ShotTotals) => string | number, period = filter.period, main = false) {
    return (
      <tr key={label}>
        <th scope="row" className={`py-1 text-left font-normal whitespace-nowrap ${main ? '' : 'text-muted'}`}>
          {label}
        </th>
        {SIDES.map((side) => (
          <td key={side} className={`py-1 pl-3 text-right tabular-nums ${main ? 'text-2xl font-bold' : ''}`}>
            {isShown(side) ? format(totals(side, period)) : '–'}
          </td>
        ))}
      </tr>
    )
  }

  return (
    <Card title="Expected goals">
      <table className="w-full text-sm">
        <thead>
          <tr className="align-bottom text-xs text-muted">
            <td />
            {SIDES.map((side) => (
              <th key={side} scope="col" className="pl-3 text-right font-normal">
                {teamName(match, side)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {row(periodLabel(filter.period), formatXg, filter.period, true)}
          {!filter.period && match.periods.map((period) => row(periodLabel(period), formatXg, period))}
          {row('Shots (on target)', ({ shots: count, onTarget }) => `${count} (${onTarget})`)}
          {row('Goals', ({ goals }) => goals)}
        </tbody>
      </table>
    </Card>
  )
}
