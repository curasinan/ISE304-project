import { Navigate, useLocation } from 'react-router-dom'
import { startPage } from '../../auth/access'
import { useAuth } from '../../auth/AuthContext'
import { AuthHeading } from './AuthHeading'
import { AuthTabs } from './AuthTabs'
import { RegisterForm } from './RegisterForm'

export function RegisterPage() {
  const { user } = useAuth()
  const { state } = useLocation()
  if (user) return <Navigate to={startPage(user)} replace />

  return (
    <>
      <AuthHeading title="Create your account">Start analysing your matches with TacticLens.</AuthHeading>
      <AuthTabs />
      <RegisterForm from={state?.from} />
    </>
  )
}
