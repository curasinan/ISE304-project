import { Navigate, Outlet, useLocation, useOutletContext } from 'react-router-dom'
import { Button } from '../components/ui/Button'
import { FullPageMessage } from '../components/ui/FullPageMessage'
import { ForbiddenPage } from '../pages/ForbiddenPage'
import { startPage, type Access } from './access'
import { useAuth } from './AuthContext'
import { useTeam } from './TeamContext'

/** Lets only signed-in users pass; others sign in first and then return to the page. */
export function RequireAuth() {
  const { status, endReason } = useAuth()
  const location = useLocation()

  if (status === 'loading') return <FullPageMessage title="Loading…" />
  if (status === 'error') {
    return (
      <FullPageMessage title="The server cannot be reached">
        <Button onClick={() => window.location.reload()}>Try again</Button>
      </FullPageMessage>
    )
  }
  if (status === 'signedOut') {
    // After a deliberate sign-out the next user starts on their own start page.
    const from = endReason === 'signedOut' ? undefined : location.pathname + location.search
    return <Navigate to="/login" replace state={{ from }} />
  }
  return <Outlet />
}

/** Shows the page only to the given roles of the selected team (FR-04). */
export function RequireAccess({ allow }: { allow: Access[] }) {
  const { user } = useAuth()
  const { membership } = useTeam()
  // The guard can stand between a layout and its pages, so it hands the context of the layout on.
  const context = useOutletContext()

  if (user && !user.is_admin && !membership) return <Navigate to="/teams/new" replace />
  const access: Access | undefined = user?.is_admin ? 'admin' : membership?.role
  return access && allow.includes(access) ? <Outlet context={context} /> : <ForbiddenPage />
}

export function StartPageRedirect() {
  const { user } = useAuth()
  return <Navigate to={user ? startPage(user) : '/login'} replace />
}
