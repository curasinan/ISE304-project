import { useState } from 'react'
import type { MatchDetail, MatchMetrics, MetricId, Side } from '../../api/types'
import { useTeam } from '../../auth/TeamContext'
import { Card } from '../../components/ui/Card'
import { SelectField } from '../../components/ui/SelectField'
import { formatMetric, METRICS } from './metrics'
import { positionOf } from './players'
import { teamName } from './shots'

const FIRST_PLAYERS = 8
const HEADERS: Partial<Record<MetricId, string>> = { minutes: 'Min', progressive_passes: 'Prog. passes' }
const COLUMNS = METRICS.filter(({ id }) =>
  ['minutes', 'passes', 'progressive_passes', 'shots', 'goals', 'xg'].includes(id),
)

/** The players of one team in line-up order with the values of FR-12 (UI-04). */
export function PlayerSummary({ match, metrics }: { match: MatchDetail; metrics: MatchMetrics }) {
  const { membership } = useTeam()
  const [side, setSide] = useState<Side>(match.away_team === membership?.team_name ? 'away' : 'home')
  const [showsAll, setShowsAll] = useState(false)

  const team = match.players.filter((player) => player.side === side)
  const players = showsAll ? team : team.slice(0, FIRST_PLAYERS)

  return (
    <Card
      title="Player summary"
      action={
        <SelectField label="Team" hideLabel value={side} onChange={(event) => setSide(event.target.value as Side)}>
          <option value="home">{match.home_team}</option>
          <option value="away">{match.away_team}</option>
        </SelectField>
      }
    >
      <div className="overflow-x-auto">
        <table aria-label={`Player summary of ${teamName(match, side)}`} className="w-full text-sm">
          <thead>
            <tr className="text-xs text-muted">
              <th scope="col" className="py-2 pr-2 text-left font-normal">
                #
              </th>
              <th scope="col" className="py-2 pr-2 text-left font-normal">
                Player
              </th>
              <th scope="col" className="py-2 pr-2 text-left font-normal">
                Pos
              </th>
              {COLUMNS.map(({ id, label }) => (
                <th key={id} scope="col" className="py-2 pl-2 text-right font-normal whitespace-nowrap">
                  {HEADERS[id] ?? label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {players.map(({ player_id, name, position, shirt_number }) => (
              <tr key={player_id} className="border-t border-line">
                <td className="py-2 pr-2 text-muted tabular-nums">{shirt_number ?? '–'}</td>
                <th scope="row" className="py-2 pr-2 text-left font-semibold">
                  {name}
                </th>
                <td className="py-2 pr-2 text-muted">{positionOf({ position }) ?? '–'}</td>
                {COLUMNS.map((metric) => (
                  <td key={metric.id} className="py-2 pl-2 text-right tabular-nums">
                    {formatMetric(metric, metrics.players[player_id]?.[metric.id])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {team.length > FIRST_PLAYERS && (
        <button
          type="button"
          onClick={() => setShowsAll(!showsAll)}
          className="mt-3 text-sm font-semibold text-brand-700 hover:underline"
        >
          {showsAll ? 'Show fewer' : `Show all ${team.length} players`}
        </button>
      )}
    </Card>
  )
}
