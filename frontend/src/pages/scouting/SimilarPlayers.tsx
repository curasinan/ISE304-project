import { useState } from 'react'
import { toApiError } from '../../api/client'
import { useSimilarPlayers } from '../../api/scouting'
import type { Gender, ScoutingPlayer, SimilarPlayer } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { ComparisonChart } from '../matches/ComparisonChart'
import { formatMetric, PLAYER_COLORS } from '../matches/metrics'
import { describePlayer, PROFILE_METRICS } from './profile'

const MAX_PLAYERS = 20
const COMPARED = 2
const HEADERS = { passes: 'Passes', passing_accuracy: 'Pass %', shots: 'Shots', xg: 'xG', defensive_actions: 'Def. actions' }
const COLUMNS = Object.entries(HEADERS).map(([id, header]) => ({
  header,
  metric: PROFILE_METRICS.find((metric) => metric.id === id)!,
}))

/** Steps 3 to 6 of UC-13: the most similar players and the comparison of two of them. */
export function SimilarPlayers({ teamId, player }: { teamId: string; player: ScoutingPlayer }) {
  const [k, setK] = useState(5)
  const [gender, setGender] = useState<Gender | ''>(player.gender ?? '')
  const [comparedIds, setComparedIds] = useState([player.profile_id])
  const { data, error, isPending, refetch } = useSimilarPlayers({
    teamId,
    profileId: player.profile_id,
    k,
    gender: gender || undefined,
  })

  const rows: (ScoutingPlayer | SimilarPlayer)[] = data ? [data.player, ...data.similar] : []
  // A player who left the list with another filter is not compared any more.
  const compared = rows.filter(({ profile_id }) => comparedIds.includes(profile_id))

  function toggle(id: string) {
    const ids = compared.map(({ profile_id }) => profile_id)
    setComparedIds(ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id])
  }

  return (
    <div className="min-w-0 space-y-4">
      <Card title={`Players similar to ${player.name}`}>
        <div className="mb-3 flex flex-wrap gap-x-4 gap-y-3">
          <SelectField label="Number of players" value={k} onChange={(event) => setK(Number(event.target.value))}>
            {Array.from({ length: MAX_PLAYERS }, (_, index) => (
              <option key={index}>{index + 1}</option>
            ))}
          </SelectField>
          <SelectField
            label="Open data"
            value={gender}
            onChange={(event) => setGender(event.target.value as Gender | '')}
          >
            {!player.gender && <option value="">Women and men</option>}
            <option value="female">Women</option>
            <option value="male">Men</option>
          </SelectField>
        </div>
        {error && <SimilarError error={error} onRetry={refetch} />}
        {isPending && (
          <p role="status" className="text-sm text-muted">
            Comparing the players…
          </p>
        )}
        {data && (
          <>
            <div className="overflow-x-auto">
              <table aria-label="Similar players" className="w-full text-sm">
                <thead>
                  <tr className="text-xs text-muted">
                    {['Compare', 'Player', 'Score', 'Min'].map((header) => (
                      <th
                        key={header}
                        scope="col"
                        className={`py-2 pr-3 font-normal ${header === 'Player' ? 'text-left' : 'text-right first:text-left'}`}
                      >
                        {header}
                      </th>
                    ))}
                    {COLUMNS.map(({ header }) => (
                      <th key={header} scope="col" className="py-2 pl-2 text-right font-normal whitespace-nowrap">
                        {header}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => {
                    const isCompared = compared.includes(row)
                    return (
                      <tr key={row.profile_id} className={`border-t border-line ${'score' in row ? '' : 'bg-canvas'}`}>
                        <td className="py-2 pr-3 pl-1">
                          <input
                            type="checkbox"
                            aria-label={`Compare ${row.name}`}
                            checked={isCompared}
                            disabled={!isCompared && compared.length === COMPARED}
                            onChange={() => toggle(row.profile_id)}
                            className="size-4 accent-brand-600"
                          />
                        </td>
                        <th scope="row" className="min-w-44 py-2 pr-3 text-left font-semibold">
                          {row.name}
                          <span className="block text-xs font-normal text-muted">{describePlayer(row)}</span>
                        </th>
                        <td className="py-2 pr-3 text-right font-semibold tabular-nums">
                          {'score' in row ? row.score.toFixed(2) : <span className="font-normal text-muted">selected</span>}
                        </td>
                        <td className="py-2 pr-3 text-right tabular-nums">{row.minutes?.toLocaleString('en') ?? '–'}</td>
                        {COLUMNS.map(({ metric }) => (
                          <td key={metric.id} className="py-2 pl-2 text-right tabular-nums">
                            {formatMetric(metric, row.profile?.[metric.id])}
                          </td>
                        ))}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {data.similar.length === 0 && <p className="mt-3 text-sm text-muted">No similar player found.</p>}
            <p className="mt-3 text-xs leading-relaxed text-muted">
              Passes, shots, xG and defensive actions (tackles and interceptions) are per 90 minutes. The score goes from 0
              to 1, where 1 is the same profile; it is not a percentage. The position is not part of the comparison.
            </p>
          </>
        )}
      </Card>
      {data && (
        <Card title="Comparison">
          {compared.length < COMPARED ? (
            <Alert tone="info">Select two players in the table to compare them.</Alert>
          ) : (
            <>
              <p className="mb-4 text-xs text-muted">
                Values per 90 minutes, except the passing accuracy and the two distances. To compare another player, clear
                one of the two boxes in the table first.
              </p>
              <ComparisonChart
                items={compared.map(({ profile_id, name, profile }, index) => ({
                  id: profile_id,
                  name,
                  color: PLAYER_COLORS[index],
                  values: profile ?? {},
                }))}
                metrics={PROFILE_METRICS}
              />
            </>
          )}
        </Card>
      )}
    </div>
  )
}

function SimilarError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const { code, message } = toApiError(error)
  // Asking again does not help a player without a profile (UC-13 E1).
  return code === 'profile_missing' ? <Alert tone="info">{message}</Alert> : <QueryError error={error} onRetry={onRetry} />
}
