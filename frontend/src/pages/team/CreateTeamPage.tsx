import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { toApiError } from '../../api/client'
import { createTeam } from '../../api/teams'
import { useAuth } from '../../auth/AuthContext'
import { useTeam } from '../../auth/TeamContext'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextField } from '../../components/ui/TextField'

/** Season label such as 2026/27; a season starts in July. */
function currentSeason(today = new Date()) {
  const start = today.getMonth() >= 6 ? today.getFullYear() : today.getFullYear() - 1
  return `${start}/${String((start + 1) % 100).padStart(2, '0')}`
}

export function CreateTeamPage() {
  const { refreshUser } = useAuth()
  const { select } = useTeam()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [season, setSeason] = useState(currentSeason)
  const [errors, setErrors] = useState<{ name?: string; season?: string; form?: string }>({})
  const [submitting, setSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const found = {
      name: name.trim() ? undefined : 'Enter a team name.',
      season: season.trim() ? undefined : 'Enter a season.',
    }
    setErrors(found)
    if (found.name || found.season) return

    setSubmitting(true)
    try {
      const team = await createTeam({ name: name.trim(), season_label: season.trim() })
      await refreshUser()
      select(team.team_id, team.seasons[0].season_id)
      navigate('/team')
    } catch (cause) {
      setErrors({ form: toApiError(cause).message })
      setSubmitting(false)
    }
  }

  return (
    <section className="mx-auto max-w-md rounded-xl border border-line bg-white p-6">
      <h1 className="text-xl font-bold">Create a team</h1>
      <p className="mt-1 mb-6 text-sm text-muted">You become the coach of the team and can invite members.</p>
      <form noValidate onSubmit={handleSubmit} className="space-y-4">
        {errors.form && <Alert tone="error">{errors.form}</Alert>}
        <TextField
          label="Team name"
          value={name}
          error={errors.name}
          onChange={(event) => setName(event.target.value)}
        />
        <TextField
          label="Season"
          value={season}
          error={errors.season}
          onChange={(event) => setSeason(event.target.value)}
        />
        <Button type="submit" disabled={submitting} className="w-full">
          Create team
        </Button>
      </form>
    </section>
  )
}
