import { api } from './client'
import type { CreateTeamRequest, Membership } from './types'

export async function createTeam(request: CreateTeamRequest) {
  const { data } = await api.post<Membership>('/teams', request)
  return data
}
