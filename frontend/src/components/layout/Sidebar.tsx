import { NavLink } from 'react-router-dom'
import statsbombLogo from '../../assets/statsbomb.png'
import type { Access } from '../../auth/access'
import { Logo } from '../Logo'
import { NAV_ITEMS } from './navigation'

interface SidebarProps {
  access: Access | null
  open: boolean
  onClose: () => void
}

/** Always visible on a desktop; opened from the top bar on a tablet. */
export function Sidebar({ access, open, onClose }: SidebarProps) {
  const items = NAV_ITEMS.filter((item) => access && item.allow.includes(access))

  return (
    <>
      {open && <div className="fixed inset-0 z-20 bg-black/40 lg:hidden" onClick={onClose} />}
      <aside
        id="sidebar"
        className={`fixed inset-y-0 left-0 z-30 w-60 flex-col bg-pitch-950 px-4 py-5 lg:sticky lg:top-0 lg:flex lg:h-screen lg:shrink-0 ${
          open ? 'flex' : 'hidden'
        }`}
      >
        <div className="mb-7 px-2">
          <Logo />
        </div>
        <nav aria-label="Main" className="flex flex-col gap-1">
          {items.map(({ path, label, icon: Icon }) => (
            <NavLink
              key={path}
              to={path}
              onClick={onClose}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm ${
                  isActive ? 'bg-pitch-800 font-semibold text-white' : 'text-white/80 hover:bg-pitch-900'
                }`
              }
            >
              <Icon size={16} aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto px-2 text-xs leading-relaxed text-white/60">
          <p>Data: StatsBomb Open Data, Metrica Sports, IDSSE/DFL open data.</p>
          {/* The terms of the open data ask for the logo; it is made for a light background. */}
          <img
            src={statsbombLogo}
            alt="StatsBomb"
            width={720}
            height={115}
            className="mt-3 h-auto w-36 rounded bg-white px-2.5 py-2"
          />
        </div>
      </aside>
    </>
  )
}
