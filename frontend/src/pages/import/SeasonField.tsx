import type { Season } from '../../api/types'
import { SelectField } from '../../components/ui/SelectField'

interface SeasonFieldProps {
  seasons: Season[]
  value: string
  onChange: (seasonId: string) => void
}

export function SeasonField({ seasons, value, onChange }: SeasonFieldProps) {
  return (
    <SelectField label="Season in your library" value={value} onChange={(event) => onChange(event.target.value)}>
      {seasons.map(({ season_id, label }) => (
        <option key={season_id} value={season_id}>
          {label}
        </option>
      ))}
    </SelectField>
  )
}
