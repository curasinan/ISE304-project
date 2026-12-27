import { useState } from 'react'
import { Outlet } from 'react-router-dom'
import { useAuth } from '../../auth/AuthContext'
import { useTeam } from '../../auth/TeamContext'
import { ChatProvider } from '../../pages/analyst/ChatProvider'
import { Sidebar } from './Sidebar'
import { TopBar } from './TopBar'

export function AppLayout() {
  const { user } = useAuth()
  const { membership } = useTeam()
  const [menuOpen, setMenuOpen] = useState(false)
  const access = user?.is_admin ? 'admin' : (membership?.role ?? null)

  return (
    <div className="flex min-h-screen">
      <Sidebar access={access} open={menuOpen} onClose={() => setMenuOpen(false)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar menuOpen={menuOpen} onOpenMenu={() => setMenuOpen(true)} />
        <main className="flex-1 p-4 lg:p-6">
          <ChatProvider>
            <Outlet />
          </ChatProvider>
        </main>
      </div>
    </div>
  )
}
