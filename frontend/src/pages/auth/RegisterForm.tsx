import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { register } from '../../api/auth'
import { toApiError } from '../../api/client'
import { PASSWORD_RULE, validateEmail, validateName, validatePassword } from '../../auth/validation'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextField } from '../../components/ui/TextField'

interface RegisterFormProps {
  /** Set for an invited person: the address is fixed and the account joins the team. */
  invitation?: { token: string; email: string }
  /** Page to open after the first sign-in. */
  from?: string
}

type Errors = Partial<Record<'name' | 'email' | 'password' | 'form', string>>

export function RegisterForm({ invitation, from }: RegisterFormProps) {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [email, setEmail] = useState(invitation?.email ?? '')
  const [password, setPassword] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const [submitting, setSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const found: Errors = {
      name: validateName(name),
      email: validateEmail(email),
      password: validatePassword(password),
    }
    setErrors(found)
    if (Object.values(found).some(Boolean)) return

    setSubmitting(true)
    try {
      await register({ name: name.trim(), email: email.trim(), password, invitation_token: invitation?.token })
      navigate('/login', {
        state: { from, email: email.trim(), notice: 'Your account was created. Sign in to continue.' },
      })
    } catch (cause) {
      const { field, message } = toApiError(cause)
      const known = field === 'name' || field === 'email' || field === 'password'
      setErrors({ [known ? field : 'form']: message })
      setSubmitting(false)
    }
  }

  return (
    <form noValidate onSubmit={handleSubmit} className="space-y-4">
      {errors.form && <Alert tone="error">{errors.form}</Alert>}
      <TextField
        label="Name"
        autoComplete="name"
        value={name}
        error={errors.name}
        onChange={(event) => setName(event.target.value)}
      />
      <TextField
        label="E-mail address"
        type="email"
        autoComplete="email"
        value={email}
        error={errors.email}
        readOnly={Boolean(invitation)}
        onChange={(event) => setEmail(event.target.value)}
      />
      <TextField
        label="Password"
        type="password"
        autoComplete="new-password"
        value={password}
        error={errors.password}
        hint={PASSWORD_RULE}
        onChange={(event) => setPassword(event.target.value)}
      />
      <Button type="submit" disabled={submitting} className="w-full">
        {submitting ? 'Creating account…' : 'Create account'}
      </Button>
    </form>
  )
}
