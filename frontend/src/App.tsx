import { Route, Routes } from 'react-router-dom'
import { RequireAccess, RequireAuth, StartPageRedirect } from './auth/guards'
import { AppLayout } from './components/layout/AppLayout'
import { NAV_ITEMS } from './components/layout/navigation'
import { AuthLayout } from './pages/auth/AuthLayout'
import { ForgotPasswordPage } from './pages/auth/ForgotPasswordPage'
import { InvitationPage } from './pages/auth/InvitationPage'
import { LoginPage } from './pages/auth/LoginPage'
import { RegisterPage } from './pages/auth/RegisterPage'
import { ResetPasswordPage } from './pages/auth/ResetPasswordPage'
import { ComingSoonPage } from './pages/ComingSoonPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { CreateTeamPage } from './pages/team/CreateTeamPage'

export function App() {
  return (
    <Routes>
      <Route element={<AuthLayout />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password/:token" element={<ResetPasswordPage />} />
        <Route path="/invitations/:token" element={<InvitationPage />} />
      </Route>
      <Route element={<RequireAuth />}>
        <Route index element={<StartPageRedirect />} />
        <Route element={<AppLayout />}>
          <Route path="/teams/new" element={<CreateTeamPage />} />
          {NAV_ITEMS.map(({ path, label, allow }) => (
            <Route key={path} element={<RequireAccess allow={allow} />}>
              <Route path={path} element={<ComingSoonPage title={label} />} />
            </Route>
          ))}
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
