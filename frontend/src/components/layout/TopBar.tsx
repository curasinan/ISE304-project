import { LogOut, Menu } from 'lucide-react'
import { useLocation } from 'react-router-dom'
import { useAuth } from '../../auth/AuthContext'
import { useTeam } from '../../auth/TeamContext'
import { NAV_ITEMS } from './navigation'

function initials(name: string) {
  const words = name.trim().split(/\s+/)
  return [words[0], words.length > 1 ? words.at(-1) : ''].map((word) => word?.[0] ?? '').join('')
}

export function TopBar({ menuOpen, onOpenMenu }: { menuOpen: boolean; onOpenMenu: () => void }) {
  const { user, signOut } = useAuth()
  const { membership, season, select } = useTeam()
  const { pathname } = useLocation()
  if (!user) return null

  const page = NAV_ITEMS.find((item) => pathname.startsWith(item.path))?.label
  const role = user.is_admin ? 'administrator' : membership?.role

  return (
    <header className="flex h-16 items-center gap-3 border-b border-line bg-white px-4 lg:px-6">
      <button
        type="button"
        aria-label="Open menu"
        aria-controls="sidebar"
        aria-expanded={menuOpen}
        onClick={onOpenMenu}
        className="rounded-lg p-2 hover:bg-canvas lg:hidden"
      >
        <Menu size={20} aria-hidden />
      </button>
      <span className="truncate text-sm font-semibold">{page}</span>

      <div className="ml-auto flex min-w-0 items-center gap-3">
        {membership && season && !user.is_admin && (
          <select
            aria-label="Team and season"
            value={`${membership.team_id}/${season.season_id}`}
            onChange={(event) => {
              const [teamId, seasonId] = event.target.value.split('/')
              select(teamId, seasonId)
            }}
            className="min-w-0 truncate rounded-lg border border-line bg-white px-3 py-2 text-sm"
          >
            {user.memberships.flatMap((m) =>
              m.seasons.map((s) => (
                <option key={s.season_id} value={`${m.team_id}/${s.season_id}`}>
                  {m.team_name} · {s.label}
                </option>
              )),
            )}
          </select>
        )}
        <span
          aria-hidden
          className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-50 text-xs font-bold text-brand-700"
        >
          {initials(user.name)}
        </span>
        <div className="hidden text-sm leading-tight sm:block">
          <div>{user.name}</div>
          {role && <div className="text-xs text-muted capitalize">{role}</div>}
        </div>
        <button
          type="button"
          aria-label="Sign out"
          title="Sign out"
          onClick={signOut}
          className="rounded-lg p-2 text-muted hover:bg-canvas hover:text-ink"
        >
          <LogOut size={18} aria-hidden />
        </button>
      </div>
    </header>
  )
}
