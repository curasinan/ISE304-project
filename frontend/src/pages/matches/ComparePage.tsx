import { useState } from 'react'
import { useMatchMetrics } from '../../api/matches'
import type { MetricId } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { ComparisonChart, type ComparedItem } from './ComparisonChart'
import { DEFAULT_METRICS, METRICS } from './metrics'
import { PlayerOptions } from './PlayerOptions'
import { useOpenMatch } from './useOpenMatch'

const TEAM_COLORS = ['#1f8a50', '#d0602b']
const PLAYER_COLORS = ['#1f8a50', '#4f6fd0']

export function ComparePage() {
  const match = useOpenMatch()
  const { data: metrics, error, refetch } = useMatchMetrics(match.match_id)
  const [mode, setMode] = useState<'teams' | 'players'>('teams')
  const [playerIds, setPlayerIds] = useState(['', ''])
  const [metricIds, setMetricIds] = useState<MetricId[]>(DEFAULT_METRICS)

  if (error) return <QueryError error={error} onRetry={refetch} />
  if (!metrics) return <p className="text-sm text-muted">Loading…</p>

  const items: ComparedItem[] =
    mode === 'teams'
      ? [
          { id: 'home', name: match.home_team, color: TEAM_COLORS[0], values: metrics.teams.home },
          { id: 'away', name: match.away_team, color: TEAM_COLORS[1], values: metrics.teams.away },
        ]
      : playerIds.flatMap((id, index) => {
          const player = match.players.find((p) => p.player_id === id)
          return player
            ? [{ id, name: player.name, color: PLAYER_COLORS[index], values: metrics.players[id] ?? {} }]
            : []
        })
  const available = METRICS.filter((metric) => (mode === 'teams' ? !metric.playerOnly : !metric.teamOnly))
  const chosen = available.map((metric) => metric.id).filter((id) => metricIds.includes(id))

  function toggle(id: MetricId) {
    setMetricIds(metricIds.includes(id) ? metricIds.filter((other) => other !== id) : [...metricIds, id])
  }

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <Card>
        <div className="mb-5 flex flex-wrap gap-x-4 gap-y-3">
          <SelectField
            label="Compare"
            value={mode}
            onChange={(event) => setMode(event.target.value as 'teams' | 'players')}
          >
            <option value="teams">Teams</option>
            <option value="players">Players</option>
          </SelectField>
          {mode === 'players' &&
            playerIds.map((id, index) => (
              <SelectField
                key={index}
                label={index === 0 ? 'First player' : 'Second player'}
                value={id}
                onChange={(event) => setPlayerIds(playerIds.map((old, i) => (i === index ? event.target.value : old)))}
              >
                <option value="">Select…</option>
                <PlayerOptions match={match} disabledId={playerIds[1 - index]} />
              </SelectField>
            ))}
        </div>
        {items.length < 2 && <Alert tone="info">Select two players to compare.</Alert>}
        {items.length === 2 && chosen.length === 0 && <Alert tone="info">Select at least one metric.</Alert>}
        {items.length === 2 && <ComparisonChart items={items} metricIds={chosen} />}
      </Card>
      <Card title="Metrics">
        <fieldset className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-sm md:grid-cols-3 xl:grid-cols-1">
          <legend className="sr-only">Metrics in the chart</legend>
          {available.map(({ id, label }) => (
            <label key={id} className="flex items-center gap-2.5">
              <input
                type="checkbox"
                checked={metricIds.includes(id)}
                onChange={() => toggle(id)}
                className="size-4 accent-brand-600"
              />
              {label}
            </label>
          ))}
        </fieldset>
      </Card>
    </div>
  )
}
