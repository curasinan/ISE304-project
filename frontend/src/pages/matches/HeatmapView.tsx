import { useHeatmap } from '../../api/matches'
import type { HeatmapFilter, MatchDetail } from '../../api/types'
import { HEAT_COLORS } from '../../components/pitch/colors'
import { Heatmap } from '../../components/pitch/Heatmap'
import { QueryError } from '../../components/ui/QueryError'
import { playerLabel } from './players'
import { teamName } from './shots'

/** The heatmap of a team or a player with its caption. */
export function HeatmapView({ match, filter }: { match: MatchDetail; filter: HeatmapFilter }) {
  const { data, error, refetch } = useHeatmap(match.match_id, filter)
  const player = match.players.find((p) => p.player_id === filter.player_id)
  const subject = player ? playerLabel(player) : teamName(match, filter.side)

  if (error) return <QueryError error={error} onRetry={refetch} />
  return (
    <>
      <Heatmap data={data} label={`Heatmap of ${subject}`} />
      <div className="mt-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-2 text-sm text-muted">
        <p aria-live="polite">
          {!data && 'Loading…'}
          {data?.events === 0 && `No actions of ${subject} in this period.`}
          {data && data.events > 0 && `All actions of ${subject}, ${data.events} events. Attacking direction →`}
        </p>
        <span className="flex items-center gap-2 text-xs">
          Few
          <span
            aria-hidden
            className="h-2 w-20 rounded-full"
            style={{ background: `linear-gradient(to right, ${HEAT_COLORS.join(', ')})` }}
          />
          Many
        </span>
      </div>
    </>
  )
}
