import type { ReactNode } from 'react'
import type { AssistantAnswer } from '../../api/types'
import { StatisticsTable } from './StatisticsTable'

const TONES = {
  model: 'bg-brand-50 text-brand-700',
  fallback: 'border border-amber-400 bg-amber-50 text-amber-900',
  sample: 'bg-amber-100 text-amber-900',
  neutral: 'bg-canvas text-ink',
}

function Badge({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  return <span className={`rounded-full px-2.5 py-1 font-semibold ${TONES[tone]}`}>{children}</span>
}

const REFUSED =
  'I cannot answer this question from the statistics of this match. Ask about possession, passing, pressing, field tilt, shots, goals or xG of a team, or about one player.'

interface AnswerProps {
  answer: AssistantAnswer
  seconds: number | undefined
  matchLabel: string
}

export function Answer({ answer, seconds, matchLabel }: AnswerProps) {
  const { status, model, fallback_used, used_stats } = answer
  const isSample = model === 'sample'

  return (
    <>
      {/* The number check of the assistant reads plain text, so the text is not rendered as Markdown. */}
      <p className="text-sm leading-relaxed break-words whitespace-pre-wrap">
        {status === 'refused' ? REFUSED : answer.answer}
      </p>
      {used_stats.length > 0 && <StatisticsTable stats={used_stats} matchLabel={matchLabel} />}
      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
        {isSample && <Badge tone="sample">Sample answer</Badge>}
        {fallback_used && <Badge tone="fallback">Local model (fallback)</Badge>}
        {!isSample && !fallback_used && <Badge tone="model">{model.startsWith('claude') ? 'Claude' : model}</Badge>}
        {status === 'no_data' && <Badge tone="neutral">No data</Badge>}
        {status === 'refused' && <Badge tone="neutral">Not answered</Badge>}
        {fallback_used && <span>The external language model did not answer.</span>}
        {seconds !== undefined && <span>Response in {seconds.toFixed(1)} s</span>}
      </div>
    </>
  )
}
