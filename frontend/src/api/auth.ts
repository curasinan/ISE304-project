import { api } from './client'
import type { Invitation, RegisterRequest, TokenResponse, User } from './types'

export async function login(email: string, password: string) {
  // The OAuth2 password flow expects a form body with a "username" field.
  const body = new URLSearchParams({ username: email, password })
  const { data } = await api.post<TokenResponse>('/auth/token', body)
  return data.access_token
}

export async function register(request: RegisterRequest) {
  await api.post('/auth/register', request)
}

export async function fetchCurrentUser() {
  const { data } = await api.get<User>('/auth/me')
  return data
}

export async function requestPasswordReset(email: string) {
  await api.post('/auth/forgot-password', { email })
}

export async function resetPassword(token: string, password: string) {
  await api.post('/auth/reset-password', { token, password })
}

export async function fetchInvitation(token: string) {
  const { data } = await api.get<Invitation>(`/invitations/${encodeURIComponent(token)}`)
  return data
}

export async function acceptInvitation(token: string) {
  await api.post(`/invitations/${encodeURIComponent(token)}/accept`)
}
