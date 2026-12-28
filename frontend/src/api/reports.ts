import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import { downloadFile } from './download'
import type { Opponent, Report, ReportRequest, ReportSummary } from './types'

const pathOf = (reportId: string) => `/reports/${encodeURIComponent(reportId)}`

export function useReports(teamId: string) {
  return useQuery({
    queryKey: ['reports', teamId],
    queryFn: async () => (await api.get<ReportSummary[]>('/reports', { params: { team_id: teamId } })).data,
  })
}

export function useReport(reportId: string) {
  return useQuery({
    queryKey: ['report', reportId],
    queryFn: async () => (await api.get<Report>(pathOf(reportId))).data,
  })
}

export function useOpponents(teamId: string) {
  return useQuery({
    queryKey: ['opponents', teamId],
    queryFn: async () => (await api.get<Opponent[]>(`/teams/${encodeURIComponent(teamId)}/opponents`)).data,
  })
}

/** One change of the reports; it is finished when the list is loaded again. */
function useReportMutation<T, R>(mutationFn: (change: T) => Promise<R>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['reports'] }),
  })
}

export function useCreateReport() {
  return useReportMutation(async (request: ReportRequest) => (await api.post<Report>('/reports', request)).data)
}

export function useShareReport() {
  return useReportMutation(({ reportId, shared }: { reportId: string; shared: boolean }) =>
    api.patch(pathOf(reportId), { shared_with_players: shared }),
  )
}

export function useDeleteReport() {
  return useReportMutation((reportId: string) => api.delete(pathOf(reportId)))
}

export const downloadReport = (reportId: string) =>
  downloadFile(`${pathOf(reportId)}/pdf`, 'application/pdf', 'tacticlens-report.pdf')
