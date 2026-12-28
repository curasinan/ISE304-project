import type { ReactNode } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { RequireAccess, RequireAuth, StartPageRedirect } from './auth/guards'
import { AppLayout } from './components/layout/AppLayout'
import { NAV_ITEMS } from './components/layout/navigation'
import { AdminLayout } from './pages/admin/AdminLayout'
import { MonitoringPage } from './pages/admin/MonitoringPage'
import { TeamsPage } from './pages/admin/TeamsPage'
import { UsersPage } from './pages/admin/UsersPage'
import { AnalystPage } from './pages/analyst/AnalystPage'
import { AuthLayout } from './pages/auth/AuthLayout'
import { ForgotPasswordPage } from './pages/auth/ForgotPasswordPage'
import { InvitationPage } from './pages/auth/InvitationPage'
import { LoginPage } from './pages/auth/LoginPage'
import { RegisterPage } from './pages/auth/RegisterPage'
import { ResetPasswordPage } from './pages/auth/ResetPasswordPage'
import { ComingSoonPage } from './pages/ComingSoonPage'
import { ImportPage } from './pages/import/ImportPage'
import { ComparePage } from './pages/matches/ComparePage'
import { HeatmapsPage } from './pages/matches/HeatmapsPage'
import { MatchesPage } from './pages/matches/MatchesPage'
import { MatchLayout } from './pages/matches/MatchLayout'
import { OverviewPage } from './pages/matches/OverviewPage'
import { PassingPage } from './pages/matches/PassingPage'
import { ShotsPage } from './pages/matches/ShotsPage'
import { NotFoundPage } from './pages/NotFoundPage'
import { ReportsPage } from './pages/reports/ReportsPage'
import { ScoutingPage } from './pages/scouting/ScoutingPage'
import { CreateTeamPage } from './pages/team/CreateTeamPage'
import { TeamPage } from './pages/team/TeamPage'

/** The pages of the menu that exist already. */
const PAGES: Record<string, ReactNode> = {
  '/team': <TeamPage />,
  '/matches': <MatchesPage />,
  '/import': <ImportPage />,
  '/analyst': <AnalystPage />,
  '/reports': <ReportsPage />,
  '/scouting': <ScoutingPage />,
}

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
          {NAV_ITEMS.filter(({ path }) => path !== '/admin').map(({ path, label, allow }) => (
            <Route key={path} element={<RequireAccess allow={allow} />}>
              <Route path={path} element={PAGES[path] ?? <ComingSoonPage title={label} />} />
            </Route>
          ))}
          <Route element={<RequireAccess allow={['admin']} />}>
            <Route path="/admin" element={<AdminLayout />}>
              <Route index element={<Navigate to="teams" replace />} />
              <Route path="users" element={<UsersPage />} />
              <Route path="teams" element={<TeamsPage />} />
              <Route path="monitoring" element={<MonitoringPage />} />
            </Route>
          </Route>
          <Route element={<RequireAccess allow={['coach', 'analyst', 'player']} />}>
            <Route path="/matches/:matchId" element={<MatchLayout />}>
              <Route index element={<Navigate to="overview" replace />} />
              <Route path="overview" element={<OverviewPage />} />
              <Route element={<RequireAccess allow={['coach', 'analyst']} />}>
                <Route path="shots" element={<ShotsPage />} />
                <Route path="heatmaps" element={<HeatmapsPage />} />
                <Route path="passing" element={<PassingPage />} />
                <Route path="compare" element={<ComparePage />} />
              </Route>
            </Route>
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
