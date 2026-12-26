import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMatches } from '../../api/matches'
import type { MatchSummary } from '../../api/types'
import { useTeam } from '../../auth/TeamContext'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { QueryError } from '../../components/ui/QueryError'
import { SelectField } from '../../components/ui/SelectField'
import { SampleBadge } from '../matches/SampleBadge'
import { useChat } from './ChatContext'
import { Conversation } from './Conversation'

/** The limit of the service (config/assistant.toml). */
const MAX_QUESTION_LENGTH = 2000

/** Questions that the statistics of the assistant can answer. */
const SUGGESTIONS = [
  'How intensively did we press compared with the opponent?',
  'Which team had the better chances (xG)?',
  'How many shots did we take, and how many were on target?',
  'Which team had more field tilt?',
]

const labelOf = (match: MatchSummary) => `${match.home_team} – ${match.away_team} · ${match.match_date}`

/** Screen UI-07: questions about one match and their answers. */
export function AnalystPage() {
  const { membership, season } = useTeam()
  const { data: matches, error, refetch } = useMatches(season?.season_id)
  const chat = useChat()
  const [params, setParams] = useSearchParams()
  const [draft, setDraft] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)

  const matchId = params.get('match') ?? chat.lastMatchId
  const match = matches?.find((m) => m.match_id === matchId)
  const teamId = membership?.team_id ?? ''
  const teamName = membership?.team_name ?? ''
  const entries = match ? chat.conversation(teamId, match.match_id) : []
  const newest = entries.at(-1)
  const isWorking = entries.some((entry) => !entry.answer && !entry.error)
  const quotaUsedUp = newest?.error?.code === 'quota_exceeded'
  const canWrite = match !== undefined && !quotaUsedUp
  const canSend = canWrite && !isWorking && draft.trim() !== ''

  function send() {
    if (!match || !canSend) return
    chat.ask({ team_id: teamId, match_id: match.match_id, question: draft.trim() })
    setDraft('')
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    send()
  }

  function handleKeyDown(event: KeyboardEvent) {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    send()
  }

  if (error) return <QueryError error={error} onRetry={refetch} />
  if (!matches) return <p className="text-sm text-muted">Loading…</p>

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <section className="flex h-[70vh] min-h-96 flex-col overflow-hidden rounded-xl border border-line bg-white xl:h-[calc(100vh-7rem)]">
        <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-3 lg:px-5">
          <h1 className="sr-only lg:not-sr-only lg:font-bold">AI analyst</h1>
          <SelectField
            label="Match"
            value={match?.match_id ?? ''}
            onChange={(event) => setParams({ match: event.target.value }, { replace: true })}
          >
            <option value="" disabled>
              Choose a match
            </option>
            {matches.map((m) => (
              <option key={m.match_id} value={m.match_id}>
                {labelOf(m)}
              </option>
            ))}
          </SelectField>
          {match && <SampleBadge source={match.source} />}
          <Button
            variant="secondary"
            className="ml-auto py-2"
            disabled={entries.length === 0}
            onClick={() => match && chat.startNewSession(teamId, match.match_id)}
          >
            New session
          </Button>
        </header>

        {match ? (
          <Conversation
            key={match.match_id}
            entries={entries}
            teamName={teamName}
            matchLabel={labelOf(match)}
            canAsk={!isWorking}
            onAskAgain={({ id, question }) => chat.askAgain({ team_id: teamId, match_id: match.match_id, question }, id)}
          />
        ) : (
          <p className="flex-1 bg-canvas/50 px-4 py-14 text-center text-sm text-muted">
            {matches.length > 0
              ? 'Choose a match first. Every question is about one match.'
              : 'There are no matches in this season yet.'}
          </p>
        )}

        <form onSubmit={handleSubmit} className="border-t border-line p-4 lg:px-5">
          <div className="flex items-end gap-3">
            <textarea
              ref={input}
              aria-label="Your question"
              aria-describedby="question-hint"
              rows={2}
              maxLength={MAX_QUESTION_LENGTH}
              value={draft}
              disabled={!canWrite}
              placeholder={quotaUsedUp ? 'The monthly AI quota is used up.' : 'Ask a question about this match…'}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleKeyDown}
              className="min-w-0 flex-1 resize-none rounded-lg border border-line bg-white px-3 py-2.5 text-sm outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-400/40 disabled:bg-canvas"
            />
            <Button type="submit" disabled={!canSend}>
              Send
            </Button>
          </div>
          <p id="question-hint" className="mt-2 text-xs text-muted">
            The assistant does not remember earlier questions, so write every question in full.
          </p>
        </form>
      </section>

      <aside aria-label="Help" className="grid content-start gap-4 md:grid-cols-2 xl:grid-cols-1">
        <Card title="Try asking">
          <ul className="space-y-2">
            {SUGGESTIONS.map((question) => (
              <li key={question}>
                <button
                  type="button"
                  disabled={!canWrite}
                  onClick={() => {
                    setDraft(question)
                    input.current?.focus()
                  }}
                  className="w-full rounded-lg border border-line px-3 py-2 text-left text-sm hover:bg-canvas disabled:opacity-60"
                >
                  {question}
                </button>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="How answers work">
          <p className="text-sm leading-relaxed text-muted">
            The assistant only uses the statistics of the chosen match. Every number in an answer is listed under it. When
            the data are missing, it says so and does not guess. The statistics are for the whole match, not for single
            halves.
          </p>
        </Card>
      </aside>
    </div>
  )
}
