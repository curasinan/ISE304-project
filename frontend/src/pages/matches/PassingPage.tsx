import { useState } from 'react'
import { usePassNetwork } from '../../api/matches'
import type { MatchDetail, PassNetworkData, Side } from '../../api/types'
import { PassNetwork } from '../../components/pitch/PassNetwork'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { periodLabel, teamName } from './shots'
import { useOpenMatch } from './useOpenMatch'

const UNTIL_SUBSTITUTION = 'until-substitution'
const MIN_PASSES = [1, 2, 3, 4, 5, 6, 8, 10]

function playerLabel(match: MatchDetail, playerId: string) {
  const player = match.players.find((p) => p.player_id === playerId)
  if (!player) return 'Unknown player'
  return player.shirt_number === null ? player.name : `#${player.shirt_number} ${player.name}`
}

function StrongestLink({ match, data, minPasses }: { match: MatchDetail; data: PassNetworkData; minPasses: number }) {
  const strongest = data.links.reduce<PassNetworkData['links'][number] | undefined>(
    (best, link) => (link.passes > (best?.passes ?? 0) ? link : best),
    undefined,
  )
  if (!strongest) return null
  if (strongest.passes < minPasses) return <>No two players have {minPasses} passes between them. </>
  return (
    <>
      Strongest link:{' '}
      <strong className="font-semibold text-ink">
        {playerLabel(match, strongest.player_a)} – {playerLabel(match, strongest.player_b)}, {strongest.passes} passes
      </strong>
      .{' '}
    </>
  )
}

export function PassingPage() {
  const match = useOpenMatch()
  const [side, setSide] = useState<Side>('home')
  const [range, setRange] = useState(UNTIL_SUBSTITUTION)
  const [minPasses, setMinPasses] = useState(4)
  const untilSubstitution = range === UNTIL_SUBSTITUTION
  const { data, error, refetch } = usePassNetwork(match.match_id, {
    side,
    period: untilSubstitution ? undefined : Number(range) || undefined,
    until_substitution: untilSubstitution || undefined,
  })

  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-3">
        <SelectField label="Team" value={side} onChange={(event) => setSide(event.target.value as Side)}>
          <option value="home">{match.home_team}</option>
          <option value="away">{match.away_team}</option>
        </SelectField>
        <SelectField label="Period" value={range} onChange={(event) => setRange(event.target.value)}>
          <option value={UNTIL_SUBSTITUTION}>Until the first substitution</option>
          <option value="">{periodLabel()}</option>
          {match.periods.map((period) => (
            <option key={period} value={period}>
              {periodLabel(period)}
            </option>
          ))}
        </SelectField>
        <SelectField label="Min. passes" value={minPasses} onChange={(event) => setMinPasses(Number(event.target.value))}>
          {MIN_PASSES.map((count) => (
            <option key={count}>{count}</option>
          ))}
        </SelectField>
        <Button variant="secondary" className="ml-auto py-2" onClick={() => setSide(side === 'home' ? 'away' : 'home')}>
          Show opponent
        </Button>
      </div>
      {error ? (
        <QueryError error={error} onRetry={refetch} />
      ) : (
        <div className="mx-auto max-w-5xl">
          <PassNetwork
            data={data}
            players={match.players}
            side={side}
            minPasses={minPasses}
            label={`Pass network of ${teamName(match, side)}`}
          />
          <p aria-live="polite" className="mt-3 text-sm leading-relaxed text-muted">
            {data ? (
              <>
                <StrongestLink match={match} data={data} minPasses={minPasses} />
                {untilSubstitution &&
                  (data.first_substitution === null
                    ? 'The team made no substitution. '
                    : `Until the first substitution (min. ${data.first_substitution}). `)}
                Node = average position, size = completed passes; line width = passes between the pair. Attacking
                direction →
              </>
            ) : (
              'Loading…'
            )}
          </p>
        </div>
      )}
    </Card>
  )
}
