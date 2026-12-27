import type { MatchDetail } from '../../api/types'
import { SelectField } from '../../components/ui/SelectField'
import { periodLabel } from './shots'

interface PeriodSelectProps {
  match: MatchDetail
  value?: number
  onChange: (period?: number) => void
}

export function PeriodSelect({ match, value, onChange }: PeriodSelectProps) {
  return (
    <SelectField label="Period" value={value ?? ''} onChange={(event) => onChange(Number(event.target.value) || undefined)}>
      <option value="">{periodLabel()}</option>
      {match.periods.map((period) => (
        <option key={period} value={period}>
          {periodLabel(period)}
        </option>
      ))}
    </SelectField>
  )
}
