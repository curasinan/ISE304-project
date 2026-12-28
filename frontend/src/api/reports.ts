import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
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

/** The PDF needs the token of the user, so a plain link to it does not work. */
export async function downloadReport(reportId: string) {
  const { data, headers } = await api.get<ArrayBuffer>(`${pathOf(reportId)}/pdf`, { responseType: 'arraybuffer' })
  const name = /filename="([^"]+)"/.exec(String(headers['content-disposition']))?.[1]
  const url = URL.createObjectURL(new Blob([data], { type: 'application/pdf' }))
  const link = document.createElement('a')
  link.href = url
  link.download = name ?? 'tacticlens-report.pdf'
  link.click()
  // Later, because some browsers read the file only after the click.
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
