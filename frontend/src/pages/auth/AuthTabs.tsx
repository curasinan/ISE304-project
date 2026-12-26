import { NavLink, useLocation } from 'react-router-dom'

const TABS = [
  { path: '/login', label: 'Sign in' },
  { path: '/register', label: 'Create account' },
]

export function AuthTabs() {
  const { state } = useLocation()
  return (
    <nav aria-label="Account" className="mb-6 flex rounded-lg bg-slate-100 p-1">
      {TABS.map(({ path, label }) => (
        <NavLink
          key={path}
          to={path}
          state={{ from: state?.from }}
          className={({ isActive }) =>
            `flex-1 rounded-md py-2 text-center text-sm font-semibold ${isActive ? 'bg-white shadow-sm' : 'text-muted'}`
          }
        >
          {label}
        </NavLink>
      ))}
    </nav>
  )
}
