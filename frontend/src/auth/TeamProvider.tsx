import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { useAuth } from './AuthContext'
import { TeamContext } from './TeamContext'

const KEY = 'tacticlens.season'

/** Holds the team and season chosen in the top bar. */
export function TeamProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const [selected, setSelected] = useState(() => localStorage.getItem(KEY))

  const select = useCallback((teamId: string, seasonId: string) => {
    const key = `${teamId}/${seasonId}`
    localStorage.setItem(KEY, key)
    setSelected(key)
  }, [])

  const value = useMemo(() => {
    const memberships = user?.memberships ?? []
    const [teamId, seasonId] = (selected ?? '').split('/')
    const membership = memberships.find((m) => m.team_id === teamId) ?? memberships[0] ?? null
    const season =
      membership?.seasons.find((s) => s.season_id === seasonId) ?? membership?.seasons.at(-1) ?? null
    return { membership, season, select }
  }, [user, selected, select])

  return <TeamContext.Provider value={value}>{children}</TeamContext.Provider>
}
