import { useQuery } from '@tanstack/react-query'
import { api } from './client'
import type { Gender, ScoutingPlayers, SimilarPlayers } from './types'

/** The players of the library and of the open data that fit the search (FR-34). */
export function useScoutingPlayers(teamId: string, search: string) {
  return useQuery({
    queryKey: ['scouting', 'players', teamId, search],
    queryFn: async ({ signal }) => {
      const params = { team_id: teamId, search: search || undefined }
      return (await api.get<ScoutingPlayers>('/scouting/players', { params, signal })).data
    },
    // The old list stays while a new search runs.
    placeholderData: (previous) => previous,
  })
}

export interface SimilarFilter {
  teamId: string
  profileId: string
  /** The number of players, 1 to 20. */
  k: number
  gender?: Gender
}

/** The k most similar players, the most similar one first (FR-33). */
export function useSimilarPlayers({ teamId, profileId, k, gender }: SimilarFilter) {
  return useQuery({
    queryKey: ['scouting', 'similar', teamId, profileId, k, gender],
    queryFn: async ({ signal }) => {
      const path = `/scouting/players/${encodeURIComponent(profileId)}/similar`
      return (await api.get<SimilarPlayers>(path, { params: { team_id: teamId, k, gender }, signal })).data
    },
    // The old list stays while the filter changes, but not for another player.
    placeholderData: (previous, query) => (query?.queryKey[3] === profileId ? previous : undefined),
  })
}
