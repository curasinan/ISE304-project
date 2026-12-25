import { useId, type SelectHTMLAttributes } from 'react'

interface SelectFieldProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label: string
  hideLabel?: boolean
}

export function SelectField({ label, hideLabel = false, ...props }: SelectFieldProps) {
  const id = useId()
  return (
    <div className="flex min-w-0 items-center gap-2">
      <label htmlFor={id} className={hideLabel ? 'sr-only' : 'text-sm text-muted'}>
        {label}
      </label>
      <select id={id} className="min-w-0 truncate rounded-lg border border-line bg-white px-3 py-2 text-sm" {...props} />
    </div>
  )
}
