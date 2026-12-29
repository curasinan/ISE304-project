import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import type {
  CreateTeamRequest,
  LibraryPlayer,
  MatchDetail,
  MatchSummary,
  Membership,
  Role,
  Season,
  SeasonSummary,
  TeamInvitation,
  TeamMembers,
} from './types'

const pathOf = (teamId: string) => `/teams/${encodeURIComponent(teamId)}`

export async function createTeam(request: CreateTeamRequest) {
  const { data } = await api.post<Membership>('/teams', request)
  return data
}

export async function addSeason(teamId: string, label: string) {
  const { data } = await api.post<Season>(`${pathOf(teamId)}/seasons`, { label })
  return data
}

/** The player summaries of a season (FR-12); not for players. */
export function useSeasonSummary(teamId: string, seasonId: string) {
  return useQuery({
    queryKey: ['season-summary', teamId, seasonId],
    queryFn: async () =>
      (await api.get<SeasonSummary>(`${pathOf(teamId)}/seasons/${encodeURIComponent(seasonId)}/players`)).data,
    // An import in the background may have added a match since the last visit.
    refetchOnMount: 'always',
  })
}

export function useTeamMembers(teamId: string) {
  return useQuery({
    queryKey: ['members', teamId],
    queryFn: async () => (await api.get<TeamMembers>(`${pathOf(teamId)}/members`)).data,
  })
}

/**
 * The players in the matches of these seasons, each once, as in the newest match. The API has no list of them, so they
 * are read from the line-ups.
 */
export function useLibraryPlayers(seasons: Season[], enabled: boolean) {
  const seasonIds = seasons.map((season) => season.season_id)
  return useQuery({
    queryKey: ['library-players', seasonIds],
    enabled,
    staleTime: 5 * 60_000,
    queryFn: async () => {
      const lists = await Promise.all(
        seasonIds.map((id) => api.get<MatchSummary[]>('/matches', { params: { season_id: id } })),
      )
      const newestFirst = lists.flatMap(({ data }) => data).sort((a, b) => b.match_date.localeCompare(a.match_date))
      const matches = await Promise.all(
        newestFirst.map(({ match_id }) => api.get<MatchDetail>(`/matches/${encodeURIComponent(match_id)}`)),
      )
      const players = new Map<string, LibraryPlayer>()
      for (const { data: match } of matches) {
        for (const { side, ...player } of match.players) {
          if (players.has(player.player_id)) continue
          players.set(player.player_id, { ...player, team: side === 'home' ? match.home_team : match.away_team })
        }
      }
      return [...players.values()]
    },
  })
}

/** One change of the members; it is finished when the list is loaded again. */
function useMembersMutation<T, R>(mutationFn: (change: T) => Promise<R>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['members'] }),
  })
}

/** An open invitation of the same address is replaced, so this also sends an invitation again. */
export function useInvite(teamId: string) {
  return useMembersMutation(
    async (request: { email: string; role: Role }) =>
      (await api.post<TeamInvitation>(`${pathOf(teamId)}/invitations`, request)).data,
  )
}

export function useCancelInvitation(teamId: string) {
  return useMembersMutation((invitationId: string) =>
    api.delete(`${pathOf(teamId)}/invitations/${encodeURIComponent(invitationId)}`),
  )
}

export function useChangeMember(teamId: string) {
  return useMembersMutation(
    ({ membershipId, ...change }: { membershipId: string; role?: Role; linked_player_id?: string | null }) =>
      api.patch(`${pathOf(teamId)}/members/${encodeURIComponent(membershipId)}`, change),
  )
}

export function useRemoveMember(teamId: string) {
  return useMembersMutation((membershipId: string) =>
    api.delete(`${pathOf(teamId)}/members/${encodeURIComponent(membershipId)}`),
  )
}
