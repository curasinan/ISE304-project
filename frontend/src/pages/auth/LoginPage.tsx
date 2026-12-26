import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { toApiError } from '../../api/client'
import { startPage } from '../../auth/access'
import { useAuth } from '../../auth/AuthContext'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { TextField } from '../../components/ui/TextField'
import { AuthHeading } from './AuthHeading'
import { AuthTabs } from './AuthTabs'

interface LoginState {
  from?: string
  notice?: string
  email?: string
}

export function LoginPage() {
  const { user, endReason, signIn } = useAuth()
  const state = (useLocation().state ?? {}) as LoginState
  const [email, setEmail] = useState(state.email ?? '')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(false)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  if (user) return <Navigate to={state.from ?? startPage(user)} replace />

  async function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!email.trim() || !password) {
      setError('Enter your e-mail address and your password.')
      return
    }
    setError('')
    setSubmitting(true)
    try {
      await signIn(email.trim(), password, remember)
    } catch (cause) {
      setError(toApiError(cause).message)
      setSubmitting(false)
    }
  }

  return (
    <>
      <AuthHeading title="Welcome back">Sign in to your TacticLens account.</AuthHeading>
      <AuthTabs />
      <form noValidate onSubmit={handleSubmit} className="space-y-4">
        {error && <Alert tone="error">{error}</Alert>}
        {!error && state.notice && <Alert tone="success">{state.notice}</Alert>}
        {!error && endReason === 'expired' && (
          <Alert tone="info">Your session has expired. Sign in again to continue where you were.</Alert>
        )}
        <TextField
          label="E-mail address"
          type="email"
          autoComplete="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <TextField
          label="Password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <label className="flex items-center gap-2 text-muted">
            <input
              type="checkbox"
              checked={remember}
              onChange={(event) => setRemember(event.target.checked)}
              className="size-4 accent-brand-600"
            />
            Keep me signed in on this device
          </label>
          <Link to="/forgot-password" className="font-semibold text-brand-600 hover:underline">
            Forgot password?
          </Link>
        </div>
        <Button type="submit" disabled={submitting} className="w-full">
          {submitting ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
      <p className="mt-6 text-sm text-muted">
        Invited to a team? Open the link in your invitation e-mail; your address is filled in for you.
      </p>
    </>
  )
}
