import { useQuery } from '@tanstack/react-query'
import { api } from './client'
import type {
  HeatmapData,
  HeatmapFilter,
  MatchDetail,
  MatchMetrics,
  MatchSummary,
  PassNetworkData,
  PassNetworkFilter,
  Shot,
} from './types'

const XG_RETRY_MS = 10_000

async function get<T>(path: string, params?: object) {
  const { data } = await api.get<T>(path, { params })
  return data
}

export function useMatches(seasonId: string | undefined) {
  return useQuery({
    queryKey: ['matches', seasonId],
    queryFn: () => get<MatchSummary[]>('/matches', { season_id: seasonId }),
    enabled: seasonId !== undefined,
    // An import in the background may have added a match since the last visit.
    refetchOnMount: 'always',
  })
}

export function useMatch(matchId: string) {
  return useQuery({
    queryKey: ['match', matchId],
    queryFn: () => get<MatchDetail>(`/matches/${matchId}`),
  })
}

export function useShots(matchId: string) {
  return useQuery({
    queryKey: ['match', matchId, 'shots'],
    queryFn: () => get<Shot[]>(`/matches/${matchId}/shots`),
    // Asks again while the xG values are being computed (UC-08 E1).
    refetchInterval: ({ state }) => (state.data?.some((shot) => shot.xg === null) ? XG_RETRY_MS : false),
  })
}

export function useHeatmap(matchId: string, filter: HeatmapFilter) {
  return useQuery({
    queryKey: ['match', matchId, 'heatmap', filter],
    queryFn: () => get<HeatmapData>(`/matches/${matchId}/heatmap`, filter),
  })
}

export function usePassNetwork(matchId: string, filter: PassNetworkFilter) {
  return useQuery({
    queryKey: ['match', matchId, 'pass-network', filter],
    queryFn: () => get<PassNetworkData>(`/matches/${matchId}/pass-network`, filter),
  })
}

export function useMatchMetrics(matchId: string) {
  return useQuery({
    queryKey: ['match', matchId, 'metrics'],
    queryFn: () => get<MatchMetrics>(`/matches/${matchId}/metrics`),
  })
}
