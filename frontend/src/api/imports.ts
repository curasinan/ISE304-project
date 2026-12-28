import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { api } from './client'
import { downloadFile } from './download'
import type { ImportJob, ImportOffers, ImportRequest, ImportSource, UploadRequest } from './types'

const JOB_RETRY_MS = 2_000

export const isActive = ({ status }: ImportJob) => status === 'queued' || status === 'running'

export function useImportOffers(source: ImportSource, teamId: string, search: string) {
  return useQuery({
    queryKey: ['import-offers', source, teamId, search],
    queryFn: async ({ signal }) => {
      const params = { team_id: teamId, search: search || undefined }
      return (await api.get<ImportOffers>(`/import-sources/${source}/matches`, { params, signal })).data
    },
    // The old list stays while a new search runs, but not for another source.
    placeholderData: (previous, query) => (query?.queryKey[1] === source ? previous : undefined),
  })
}

/** The imports of the team; asks again while one of them is not finished (FR-08). */
export function useImportJobs(teamId: string) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: ['import-jobs', teamId],
    queryFn: async () => (await api.get<ImportJob[]>('/imports', { params: { team_id: teamId } })).data,
    refetchInterval: ({ state }) => (state.data?.some(isActive) ? JOB_RETRY_MS : false),
    refetchOnMount: 'always',
  })
  const imported = query.data?.flatMap(({ match_id }) => match_id ?? []).join()

  // A new match changes everything that is read from the library.
  useEffect(() => {
    if (!imported) return
    for (const key of ['matches', 'import-offers', 'library-players', 'opponents', 'scouting']) {
      queryClient.invalidateQueries({ queryKey: [key] })
    }
  }, [imported, queryClient])

  return query
}

function useImportMutation<T>(mutationFn: (request: T) => Promise<{ data: ImportJob }>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (request: T) => (await mutationFn(request)).data,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['import-jobs'] }),
  })
}

export const useStartImport = () => useImportMutation((request: ImportRequest) => api.post('/imports', request))

export const useUploadMatch = () =>
  useImportMutation((request: UploadRequest) => api.postForm('/imports/upload', request))

export const useRetryImport = () =>
  useImportMutation((jobId: string) => api.post(`/imports/${encodeURIComponent(jobId)}/retry`))

export const downloadTemplate = (ending: 'csv' | 'json') =>
  downloadFile(
    `/imports/template.${ending}`,
    ending === 'csv' ? 'text/csv' : 'application/json',
    `tacticlens-template.${ending}`,
  )
