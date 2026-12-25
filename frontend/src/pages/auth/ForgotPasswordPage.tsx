import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { requestPasswordReset } from '../../api/auth'
import { toApiError } from '../../api/client'
import { validateEmail } from '../../auth/validation'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextField } from '../../components/ui/TextField'
import { AuthHeading } from './AuthHeading'

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [fieldError, setFieldError] = useState<string>()
  const [formError, setFormError] = useState('')
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent'>('idle')

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    const invalid = validateEmail(email)
    setFieldError(invalid)
    setFormError('')
    if (invalid) return

    setStatus('sending')
    try {
      await requestPasswordReset(email.trim())
      setStatus('sent')
    } catch (cause) {
      setFormError(toApiError(cause).message)
      setStatus('idle')
    }
  }

  return (
    <>
      <AuthHeading title="Reset your password">We send you a link to choose a new password.</AuthHeading>
      {status === 'sent' ? (
        <Alert tone="success">
          If an account exists for this address, a reset link was sent. The link works once and for a limited time.
        </Alert>
      ) : (
        <form noValidate onSubmit={handleSubmit} className="space-y-4">
          {formError && <Alert tone="error">{formError}</Alert>}
          <TextField
            label="E-mail address"
            type="email"
            autoComplete="email"
            value={email}
            error={fieldError}
            onChange={(event) => setEmail(event.target.value)}
          />
          <Button type="submit" disabled={status === 'sending'} className="w-full">
            Send reset link
          </Button>
        </form>
      )}
      <Link to="/login" className="mt-6 inline-block text-sm font-semibold text-brand-600 hover:underline">
        Back to sign in
      </Link>
    </>
  )
}
