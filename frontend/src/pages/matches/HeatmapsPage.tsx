import { useState } from 'react'
import type { Side } from '../../api/types'
import { Card } from '../../components/ui/Card'
import { SelectField } from '../../components/ui/SelectField'
import { HeatmapView } from './HeatmapView'
import { PeriodSelect } from './PeriodSelect'
import { PlayerOptions } from './PlayerOptions'
import { useOpenMatch } from './useOpenMatch'

export function HeatmapsPage() {
  const match = useOpenMatch()
  const [side, setSide] = useState<Side>('home')
  const [playerId, setPlayerId] = useState('')
  const [period, setPeriod] = useState<number>()

  return (
    <Card>
      <div className="mb-4 flex flex-wrap gap-x-4 gap-y-3">
        <SelectField
          label="Team"
          value={side}
          onChange={(event) => {
            setSide(event.target.value as Side)
            setPlayerId('')
          }}
        >
          <option value="home">{match.home_team}</option>
          <option value="away">{match.away_team}</option>
        </SelectField>
        <SelectField label="Player" value={playerId} onChange={(event) => setPlayerId(event.target.value)}>
          <option value="">Whole team</option>
          <PlayerOptions match={match} side={side} />
        </SelectField>
        <PeriodSelect match={match} value={period} onChange={setPeriod} />
      </div>
      <div className="mx-auto max-w-5xl">
        <HeatmapView match={match} filter={{ side, player_id: playerId || undefined, period }} />
      </div>
    </Card>
  )
}
