import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import type { AdminUser, PlatformUsage, Role } from './types'

export function useAdminUsers() {
  return useQuery({
    queryKey: ['admin', 'users'],
    queryFn: async () => (await api.get<AdminUser[]>('/admin/users')).data,
  })
}

/** `month` is a calendar month in UTC, written as 2026-12. */
export function usePlatformUsage(month: string) {
  return useQuery({
    queryKey: ['admin', 'usage', month],
    queryFn: async () => (await api.get<PlatformUsage>('/admin/usage', { params: { month } })).data,
  })
}

/** One change by the administrator; afterwards the lists are loaded again. */
function useAdminMutation<T>(mutationFn: (change: T) => Promise<unknown>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['admin'] }),
  })
}

export function useUpdateUser() {
  return useAdminMutation(({ userId, ...change }: { userId: string; is_admin?: boolean; is_active?: boolean }) =>
    api.patch(`/admin/users/${encodeURIComponent(userId)}`, change),
  )
}

export function useUpdateRole() {
  return useAdminMutation(({ membershipId, role }: { membershipId: string; role: Role }) =>
    api.patch(`/admin/memberships/${encodeURIComponent(membershipId)}`, { role }),
  )
}

export function useSetQuota() {
  return useAdminMutation(({ teamId, monthly_quota_usd }: { teamId: string; monthly_quota_usd: number }) =>
    api.put(`/admin/teams/${encodeURIComponent(teamId)}/quota`, { monthly_quota_usd }),
  )
}
