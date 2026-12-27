import { useState } from 'react'
import { useShots } from '../../api/matches'
import type { MatchDetail, Side } from '../../api/types'
import { ShotMap } from '../../components/pitch/ShotMap'
import { Alert } from '../../components/ui/Alert'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { ExpectedGoalsCard } from './ExpectedGoalsCard'
import { HeatmapView } from './HeatmapView'
import { PeriodSelect } from './PeriodSelect'
import { PlayerOptions } from './PlayerOptions'
import { describeShot, filterShots, type ShotFilter } from './shots'
import { TeamDot } from './TeamDot'
import { useOpenMatch } from './useOpenMatch'

function Legend({ match }: { match: MatchDetail }) {
  return (
    <ul className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted">
      <li className="flex items-center gap-1.5">
        <TeamDot side="home" /> {match.home_team} →
      </li>
      <li className="flex items-center gap-1.5">
        ← {match.away_team} <TeamDot side="away" />
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden className="size-3 rounded-full bg-muted" /> goal
      </li>
      <li className="flex items-center gap-1.5">
        <span aria-hidden className="size-3 rounded-full border-2 border-muted" /> no goal
      </li>
      <li>size = xG</li>
    </ul>
  )
}

export function ShotsPage() {
  const match = useOpenMatch()
  const { data: shots, error, refetch } = useShots(match.match_id)
  const [filter, setFilter] = useState<ShotFilter>({})
  const [selectedId, setSelectedId] = useState<string>()
  // The first outfield player, until another one is chosen.
  const [heatmapPlayerId, setHeatmapPlayerId] = useState(
    () => (match.players.find((player) => player.position !== 'GK') ?? match.players[0])?.player_id,
  )

  if (error) return <QueryError error={error} onRetry={refetch} />
  if (!shots) return <p className="text-sm text-muted">Loading…</p>

  const shown = filterShots(shots, filter)
  const selected = shown.find((shot) => shot.event_id === selectedId)
  const heatmapPlayer = match.players.find((player) => player.player_id === heatmapPlayerId)

  function selectTeam(side?: Side) {
    const player = match.players.find((p) => p.player_id === filter.playerId)
    setFilter({ ...filter, side, playerId: !side || player?.side === side ? filter.playerId : undefined })
  }

  function selectPlayer(playerId?: string) {
    setFilter({ ...filter, playerId })
    if (playerId) setHeatmapPlayerId(playerId)
  }

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <Card>
        <div className="mb-3 flex flex-wrap gap-x-4 gap-y-3">
          <SelectField
            label="Team"
            value={filter.side ?? ''}
            onChange={(event) => selectTeam((event.target.value as Side) || undefined)}
          >
            <option value="">Both teams</option>
            <option value="home">{match.home_team}</option>
            <option value="away">{match.away_team}</option>
          </SelectField>
          <SelectField
            label="Player"
            value={filter.playerId ?? ''}
            onChange={(event) => selectPlayer(event.target.value || undefined)}
          >
            <option value="">All players</option>
            <PlayerOptions match={match} side={filter.side} />
          </SelectField>
          <PeriodSelect match={match} value={filter.period} onChange={(period) => setFilter({ ...filter, period })} />
        </div>
        <Legend match={match} />
        {shots.some((shot) => shot.xg === null) && (
          <div className="mb-3">
            <Alert tone="info">The xG values are being computed. Until then all shots have the same size.</Alert>
          </div>
        )}
        <ShotMap
          shots={shown}
          selectedId={selectedId}
          onSelect={(shot) => setSelectedId(shot.event_id)}
          describe={(shot) => describeShot(match, shot)}
        />
        <p aria-live="polite" className="mt-3 min-h-10 text-sm text-muted sm:min-h-5">
          {selected ? (
            <strong className="font-semibold text-ink">{describeShot(match, selected)}</strong>
          ) : (
            'Hover or tap a marker for the shot details.'
          )}
        </p>
      </Card>
      <div className="grid items-start gap-4 md:grid-cols-2 xl:grid-cols-1">
        <ExpectedGoalsCard match={match} shots={shots} filter={filter} />
        {heatmapPlayer && (
          <Card
            title="Heatmap"
            action={
              <SelectField
                label="Heatmap player"
                hideLabel
                value={heatmapPlayer.player_id}
                onChange={(event) => setHeatmapPlayerId(event.target.value)}
              >
                <PlayerOptions match={match} />
              </SelectField>
            }
          >
            <HeatmapView match={match} filter={{ side: heatmapPlayer.side, player_id: heatmapPlayer.player_id }} />
          </Card>
        )}
      </div>
    </div>
  )
}
