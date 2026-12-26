import type { Side } from '../../api/types'

export function TeamDot({ side }: { side: Side }) {
  return (
    <span
      aria-hidden
      className={`inline-block size-3 shrink-0 rounded-full ${side === 'home' ? 'bg-brand-600' : 'bg-away'}`}
    />
  )
}
