import { useState } from 'react'
import { useSeasonSummary } from '../../api/teams'
import type { MatchDetail, MatchMetrics, MetricId, MetricValues, Side } from '../../api/types'
import { useTeam } from '../../auth/TeamContext'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { formatMetric, METRICS } from './metrics'
import { positionOf } from './players'
import { teamName } from './shots'

const FIRST_PLAYERS = 8
const HEADERS: Partial<Record<MetricId, string>> = { minutes: 'Min', progressive_passes: 'Prog. passes' }
const COLUMNS = METRICS.filter(({ id }) =>
  ['minutes', 'passes', 'progressive_passes', 'shots', 'goals', 'xg'].includes(id),
)

/** The players of one team with the values of FR-12, in this match or summed over its season (UI-04). */
export function PlayerSummary({ match, metrics }: { match: MatchDetail; metrics: MatchMetrics }) {
  const { membership } = useTeam()
  const [side, setSide] = useState<Side>(match.away_team === membership?.team_name ? 'away' : 'home')
  const [showsSeason, setShowsSeason] = useState(false)

  const team = teamName(match, side)
  // A match has only the label of its season; a team has each label once.
  const season = membership?.seasons.find(({ label }) => label === match.season_label)

  return (
    <Card
      title="Player summary"
      action={
        <div className="flex min-w-0 flex-wrap justify-end gap-2">
          {season && (
            <SelectField
              label="Matches"
              hideLabel
              value={showsSeason ? 'season' : 'match'}
              onChange={(event) => setShowsSeason(event.target.value === 'season')}
            >
              <option value="match">This match</option>
              <option value="season">Season {season.label}</option>
            </SelectField>
          )}
          <SelectField label="Team" hideLabel value={side} onChange={(event) => setSide(event.target.value as Side)}>
            <option value="home">{match.home_team}</option>
            <option value="away">{match.away_team}</option>
          </SelectField>
        </div>
      }
    >
      {showsSeason && membership && season ? (
        <SeasonPlayers teamId={membership.team_id} seasonId={season.season_id} team={team} />
      ) : (
        <PlayerTable
          label={`Player summary of ${team}`}
          rows={match.players
            .filter((player) => player.side === side)
            .map(({ player_id, name, position, shirt_number }) => ({
              player_id,
              name,
              number: shirt_number ?? '–',
              position: positionOf({ position }) ?? '–',
              values: metrics.players[player_id],
            }))}
        />
      )}
    </Card>
  )
}

function SeasonPlayers({ teamId, seasonId, team }: { teamId: string; seasonId: string; team: string }) {
  const { data: season, error, refetch } = useSeasonSummary(teamId, seasonId)

  if (error) return <QueryError error={error} onRetry={refetch} />
  if (!season) return <p className="text-sm text-muted">Loading…</p>

  const players = season.players.filter((player) => player.team_name === team)
  const isIncomplete = players.some((player) => COLUMNS.some(({ id }) => player[id] == null))

  return (
    <>
      <p className="mb-2 text-xs text-muted">
        {season.label} · sums over the matches in your library ({season.matches})
        {isIncomplete && ' · “–”: the value is missing in at least one match'}
      </p>
      <PlayerTable
        isSeason
        label={`Player summary of ${team} in the season ${season.label}`}
        rows={players.map((player) => ({ ...player, values: player }))}
      />
    </>
  )
}

interface PlayerRow {
  player_id: string
  name: string
  values: MetricValues | undefined
  /** Only for one match. */
  number?: number | string
  position?: string
  /** Only for a season. */
  matches?: number
}

/** The rows of a match have a shirt number and a position, the rows of a season the number of matches. */
function PlayerTable({ label, rows, isSeason = false }: { label: string; rows: PlayerRow[]; isSeason?: boolean }) {
  const [showsAll, setShowsAll] = useState(false)
  const players = showsAll ? rows : rows.slice(0, FIRST_PLAYERS)

  return (
    <>
      <div className="overflow-x-auto">
        <table aria-label={label} className="w-full text-sm">
          <thead>
            <tr className="text-xs text-muted">
              {!isSeason && (
                <th scope="col" className="py-2 pr-2 text-left font-normal">
                  #
                </th>
              )}
              <th scope="col" className="py-2 pr-2 text-left font-normal">
                Player
              </th>
              {isSeason ? (
                <th scope="col" className="py-2 pl-2 text-right font-normal">
                  Matches
                </th>
              ) : (
                <th scope="col" className="py-2 pr-2 text-left font-normal">
                  Pos
                </th>
              )}
              {COLUMNS.map((metric) => (
                <th key={metric.id} scope="col" className="py-2 pl-2 text-right font-normal whitespace-nowrap">
                  {HEADERS[metric.id] ?? metric.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {players.map(({ player_id, name, number, position, matches, values }) => (
              <tr key={player_id} className="border-t border-line">
                {!isSeason && <td className="py-2 pr-2 text-muted tabular-nums">{number}</td>}
                <th scope="row" className="py-2 pr-2 text-left font-semibold">
                  {name}
                </th>
                {isSeason ? (
                  <td className="py-2 pl-2 text-right tabular-nums">{matches}</td>
                ) : (
                  <td className="py-2 pr-2 text-muted">{position}</td>
                )}
                {COLUMNS.map((metric) => (
                  <td key={metric.id} className="py-2 pl-2 text-right tabular-nums">
                    {formatMetric(metric, values?.[metric.id])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > FIRST_PLAYERS && (
        <button
          type="button"
          onClick={() => setShowsAll(!showsAll)}
          className="mt-3 text-sm font-semibold text-brand-700 hover:underline"
        >
          {showsAll ? 'Show fewer' : `Show all ${rows.length} players`}
        </button>
      )}
    </>
  )
}
