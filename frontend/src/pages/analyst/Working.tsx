import { LoaderCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { ANSWER_TIMEOUT_MINUTES } from '../../api/assistant'

const SLOW_SECONDS = 10

const secondsSince = (time: number) => Math.max(0, Math.floor((Date.now() - time) / 1000))

/** Shown until the answer is there; the service sends it in one piece. */
export function Working({ since }: { since: number }) {
  const [seconds, setSeconds] = useState(() => secondsSince(since))

  useEffect(() => {
    const timer = setInterval(() => setSeconds(secondsSince(since)), 1000)
    return () => clearInterval(timer)
  }, [since])

  return (
    <div className="text-sm">
      <p className="flex items-center gap-2">
        <LoaderCircle size={16} aria-hidden className="shrink-0 animate-spin text-brand-600 motion-reduce:animate-none" />
        The assistant is working…
        {/* Hidden from screen readers, which would read every second aloud. */}
        <span aria-hidden className="text-muted tabular-nums">
          {seconds} s
        </span>
      </p>
      {seconds >= SLOW_SECONDS && (
        <p className="mt-2 text-muted">
          This takes longer than usual. It can take up to {ANSWER_TIMEOUT_MINUTES} minutes. You can open other pages; the
          answer will appear here.
        </p>
      )}
    </div>
  )
}
