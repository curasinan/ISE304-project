import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { resetPassword } from '../../api/auth'
import { toApiError } from '../../api/client'
import type { ApiErrorBody } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { PASSWORD_RULE, validatePassword } from '../../auth/validation'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextField } from '../../components/ui/TextField'
import { AuthHeading } from './AuthHeading'

export function ResetPasswordPage() {
  const { token = '' } = useParams()
  const { signOut } = useAuth()
  const navigate = useNavigate()
  const [password, setPassword] = useState('')
  const [fieldError, setFieldError] = useState<string>()
  const [formError, setFormError] = useState<ApiErrorBody>()
  const [submitting, setSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const invalid = validatePassword(password)
    setFieldError(invalid)
    setFormError(undefined)
    if (invalid) return

    setSubmitting(true)
    try {
      await resetPassword(token, password)
      // The reset invalidates the old tokens, also one that is still stored in this browser.
      signOut()
      navigate('/login', { state: { notice: 'Your password was changed. Sign in with the new password.' } })
    } catch (cause) {
      const error = toApiError(cause)
      if (error.field === 'password') setFieldError(error.message)
      else setFormError(error)
      setSubmitting(false)
    }
  }

  return (
    <>
      <AuthHeading title="Choose a new password">The reset link works only once.</AuthHeading>
      <form noValidate onSubmit={handleSubmit} className="space-y-4">
        {formError && (
          <Alert tone="error">
            {formError.message}{' '}
            {formError.code === 'invalid_reset_link' && (
              <Link to="/forgot-password" className="font-semibold underline">
                Request a new link
              </Link>
            )}
          </Alert>
        )}
        <TextField
          label="New password"
          type="password"
          autoComplete="new-password"
          value={password}
          error={fieldError}
          hint={PASSWORD_RULE}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Button type="submit" disabled={submitting} className="w-full">
          Save new password
        </Button>
      </form>
    </>
  )
}
