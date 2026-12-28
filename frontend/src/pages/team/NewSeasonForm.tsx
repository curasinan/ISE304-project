import { useState, type FormEvent } from 'react'
import { toApiError } from '../../api/client'
import { addSeason } from '../../api/teams'
import type { Membership } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { useTeam } from '../../auth/TeamContext'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { TextField } from '../../components/ui/TextField'
import { nextSeason } from './season'

/** Adds a season to the team and opens it. */
export function NewSeasonForm({ membership, onClose }: { membership: Membership; onClose: () => void }) {
  const { refreshUser } = useAuth()
  const { select } = useTeam()
  const [label, setLabel] = useState(() => nextSeason(membership.seasons.map((s) => s.label).sort().at(-1)))
  const [error, setError] = useState<string>()
  const [submitting, setSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!label.trim()) return setError('Enter a season.')
    setSubmitting(true)
    try {
      const season = await addSeason(membership.team_id, label.trim())
      await refreshUser()
      select(membership.team_id, season.season_id)
      onClose()
    } catch (cause) {
      setError(toApiError(cause).message)
      setSubmitting(false)
    }
  }

  return (
    <Card title="New season">
      <form noValidate onSubmit={handleSubmit} className="flex flex-wrap items-end gap-3">
        <TextField
          autoFocus
          label="Season"
          maxLength={20}
          value={label}
          error={error}
          onChange={(event) => setLabel(event.target.value)}
        />
        <Button variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={submitting}>
          Add season
        </Button>
      </form>
    </Card>
  )
}
