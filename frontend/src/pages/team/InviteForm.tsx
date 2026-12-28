import { useState, type FormEvent } from 'react'
import { toApiError } from '../../api/client'
import { useInvite } from '../../api/teams'
import type { Role } from '../../api/types'
import { validateEmail } from '../../auth/validation'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { SelectField } from '../../components/ui/SelectField'
import { TextField } from '../../components/ui/TextField'
import { ROLE_TEXT, ROLES } from './roles'

/** Invites one person by e-mail (UC-03, steps 3 and 4). */
export function InviteForm({ teamId, onSent }: { teamId: string; onSent: (email: string) => void }) {
  const invite = useInvite(teamId)
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('player')
  const [errors, setErrors] = useState<{ email?: string; form?: string }>({})

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const problem = validateEmail(email)
    setErrors({ email: problem })
    if (problem) return
    try {
      const invitation = await invite.mutateAsync({ email: email.trim(), role })
      setEmail('')
      onSent(invitation.email)
    } catch (cause) {
      const { field, message } = toApiError(cause)
      setErrors(field === 'email' ? { email: message } : { form: message })
    }
  }

  return (
    <Card title="Invite a member">
      <p className="mb-4 text-sm text-muted">The person gets an e-mail with a link that works once.</p>
      <form noValidate onSubmit={handleSubmit} className="space-y-4">
        {errors.form && <Alert tone="error">{errors.form}</Alert>}
        <TextField
          label="E-mail address"
          type="email"
          value={email}
          error={errors.email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <div className="space-y-1.5">
          <SelectField label="Role" value={role} onChange={(event) => setRole(event.target.value as Role)}>
            {ROLES.map((value) => (
              <option key={value} value={value}>
                {value[0].toUpperCase() + value.slice(1)}
              </option>
            ))}
          </SelectField>
          <p className="text-xs text-muted">{ROLE_TEXT[role]}</p>
        </div>
        <Button type="submit" disabled={invite.isPending} className="w-full">
          {invite.isPending ? 'Sending…' : 'Send invitation'}
        </Button>
      </form>
    </Card>
  )
}
