import type { ReactNode } from 'react'
import { Button } from './Button'

interface ConfirmProps {
  /** Names the box for screen readers, for example "Confirm the deletion". */
  label: string
  action: string
  disabled: boolean
  onCancel: () => void
  onConfirm: () => void
  children: ReactNode
}

/** Asks before a change that is hard to undo; the focus starts on "Cancel". */
export function Confirm({ label, action, disabled, onCancel, onConfirm, children }: ConfirmProps) {
  return (
    <div
      role="group"
      aria-label={label}
      className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm"
    >
      <span className="mr-auto">{children}</span>
      <span className="flex gap-3">
        <Button autoFocus variant="secondary" className="py-2" onClick={onCancel}>
          Cancel
        </Button>
        <Button className="py-2" disabled={disabled} onClick={onConfirm}>
          {action}
        </Button>
      </span>
    </div>
  )
}
