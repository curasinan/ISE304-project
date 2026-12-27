import { NavLink, Outlet } from 'react-router-dom'
import { SampleBadge } from '../matches/SampleBadge'

const TABS = [
  { path: 'users', label: 'Users' },
  { path: 'teams', label: 'Teams, storage & AI quotas' },
  { path: 'monitoring', label: 'Monitoring' },
]

/** Screen UI-09: the header and the tabs of the admin panel. */
export function AdminLayout() {
  return (
    <>
      <header>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-xl font-bold">Admin panel</h1>
          {import.meta.env.VITE_ENABLE_MOCKS === 'true' && <SampleBadge source="sample" />}
        </div>
        <p className="mt-1 text-sm text-muted">Users, teams, storage and AI cost of the whole platform.</p>
      </header>
      <nav aria-label="Admin panel" className="mt-3 mb-4 flex overflow-x-auto border-b border-line text-sm">
        {TABS.map(({ path, label }) => (
          <NavLink
            key={path}
            to={path}
            className={({ isActive }) =>
              `border-b-2 px-4 py-2.5 whitespace-nowrap ${
                isActive
                  ? 'border-brand-600 font-semibold text-brand-700'
                  : 'border-transparent text-muted hover:text-ink'
              }`
            }
          >
            {label}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </>
  )
}
