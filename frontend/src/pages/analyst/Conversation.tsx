import { useEffect, useRef } from 'react'
import { Alert } from '../../components/ui/Alert'
import { Answer } from './Answer'
import type { ChatEntry } from './ChatContext'
import { errorText } from './errors'
import { Working } from './Working'

interface ConversationProps {
  entries: ChatEntry[]
  teamName: string
  matchLabel: string
  /** False while another question is being answered. */
  canAsk: boolean
  onAskAgain: (entry: ChatEntry) => void
}

export function Conversation({ entries, teamName, matchLabel, canAsk, onAskAgain }: ConversationProps) {
  const box = useRef<HTMLDivElement>(null)
  const last = useRef<HTMLLIElement>(null)
  const newest = entries.at(-1)

  // Brings the newest question to the top, so that a long answer is read from its beginning.
  useEffect(() => {
    if (box.current && last.current) box.current.scrollTop = last.current.offsetTop - 16
  }, [newest?.id, newest?.answer, newest?.error])

  return (
    <div
      ref={box}
      role="log"
      aria-label="Conversation"
      tabIndex={0}
      className="relative min-h-0 flex-1 overflow-y-auto bg-canvas/50 p-4 lg:p-5"
    >
      {entries.length === 0 && (
        <p className="py-10 text-center text-sm text-muted">Ask your first question about this match.</p>
      )}
      <ol className="space-y-5">
        {entries.map((entry) => (
          <li key={entry.id} ref={entry === newest ? last : undefined} className="space-y-3">
            <p className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-brand-600 px-4 py-2.5 text-sm break-words whitespace-pre-wrap text-white">
              <span className="sr-only">You: </span>
              {entry.question}
            </p>
            <div className="w-fit max-w-full lg:max-w-[92%]">
              <EntryResult {...{ entry, teamName, matchLabel, canAsk, onAskAgain }} />
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

function EntryResult({
  entry,
  teamName,
  matchLabel,
  canAsk,
  onAskAgain,
}: Omit<ConversationProps, 'entries'> & { entry: ChatEntry }) {
  if (!entry.error) {
    return (
      <div className="rounded-2xl rounded-bl-sm border border-line bg-white p-4">
        {entry.answer ? (
          <Answer answer={entry.answer} seconds={entry.seconds} matchLabel={matchLabel} />
        ) : (
          <Working since={entry.askedAt} />
        )}
      </div>
    )
  }

  const { text, canAskAgain } = errorText(entry.error, teamName)
  return (
    <Alert tone="error">
      {text}{' '}
      {canAskAgain && (
        <button
          type="button"
          disabled={!canAsk}
          onClick={() => onAskAgain(entry)}
          className="font-semibold underline disabled:opacity-60"
        >
          Ask again
        </button>
      )}
    </Alert>
  )
}
