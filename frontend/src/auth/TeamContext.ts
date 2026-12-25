import { createContext, useContext } from 'react'
import type { Membership, Season } from '../api/types'

export interface TeamContextValue {
  membership: Membership | null
  season: Season | null
  select: (teamId: string, seasonId: string) => void
}

export const TeamContext = createContext<TeamContextValue | null>(null)

export function useTeam() {
  const value = useContext(TeamContext)
  if (!value) throw new Error('useTeam must be used inside TeamProvider')
  return value
}
