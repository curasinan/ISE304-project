import { useState, type FormEvent } from 'react'
import { toApiError } from '../../api/client'
import { useMatches } from '../../api/matches'
import { useCreateReport, useOpponents } from '../../api/reports'
import type { Membership, Report, ReportRequest, ReportType, Season } from '../../api/types'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { TYPE_LABELS } from './reportText'

interface ReportGeneratorProps {
  membership: Membership
  season: Season | null
  /** The match from which the user came here. */
  startMatchId: string | null
  onCreated: (report: Report) => void
}

/** Chooses the match or the opponent and makes the report (UC-12, steps 1 and 2). */
export function ReportGenerator({ membership, season, startMatchId, onCreated }: ReportGeneratorProps) {
  const teamId = membership.team_id
  const isCoach = membership.role === 'coach'
  const matches = useMatches(season?.season_id)
  const opponents = useOpponents(teamId)
  const createReport = useCreateReport()
  const [chosenType, setType] = useState<ReportType>('post_match')
  const [matchId, setMatchId] = useState(startMatchId)
  const [opponentName, setOpponentName] = useState('')

  // Analysts write scouting reports only (UC-12, UT-02).
  const type = isCoach ? chosenType : 'scouting'
  const { error, refetch, data } = type === 'post_match' ? matches : opponents
  const match = matches.data?.find((m) => m.match_id === matchId) ?? matches.data?.[0]
  const opponent = opponents.data?.find((o) => o.name === opponentName) ?? opponents.data?.[0]

  let request: ReportRequest | undefined
  if (type === 'post_match' && match) request = { team_id: teamId, type, match_id: match.match_id }
  if (type === 'scouting' && opponent) request = { team_id: teamId, type, opponent_name: opponent.name }

  function generate(wanted: ReportRequest) {
    createReport.mutate(wanted, { onSuccess: onCreated })
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (request) generate(request)
  }

  return (
    <div className="space-y-3">
      <form onSubmit={handleSubmit} className="flex flex-wrap items-center gap-3">
        {isCoach ? (
          <SelectField
            label="Report type"
            hideLabel
            value={type}
            onChange={(event) => setType(event.target.value as ReportType)}
          >
            {Object.entries(TYPE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </SelectField>
        ) : (
          <span className="text-sm">{TYPE_LABELS.scouting}</span>
        )}
        {type === 'post_match' && match && (
          <SelectField label="Match" value={match.match_id} onChange={(event) => setMatchId(event.target.value)}>
            {matches.data?.map((m) => (
              <option key={m.match_id} value={m.match_id}>
                {m.home_team} – {m.away_team} · {m.match_date}
              </option>
            ))}
          </SelectField>
        )}
        {type === 'scouting' && opponent && (
          <SelectField label="Opponent" value={opponent.name} onChange={(event) => setOpponentName(event.target.value)}>
            {opponents.data?.map((o) => (
              <option key={o.name} value={o.name}>
                {o.name} ({o.matches === 1 ? '1 match' : `${o.matches} matches`} in library)
              </option>
            ))}
          </SelectField>
        )}
        {request && (
          <Button type="submit" className="py-2" disabled={createReport.isPending}>
            {createReport.isPending ? 'Generating…' : 'Generate'}
          </Button>
        )}
        {data?.length === 0 && (
          <p className="text-sm text-muted">
            {type === 'post_match'
              ? 'There are no matches in this season yet. Import a match first.'
              : 'There are no opponents in the library yet. Import a match of the opponent first.'}
          </p>
        )}
      </form>
      {error && <QueryError error={error} onRetry={refetch} />}
      {createReport.error && (
        <Alert tone="error">
          The report could not be generated. {toApiError(createReport.error).message}{' '}
          <button type="button" onClick={() => generate(createReport.variables)} className="font-semibold underline">
            Try again
          </button>
        </Alert>
      )}
    </div>
  )
}
