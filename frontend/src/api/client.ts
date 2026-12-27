import axios, { AxiosError } from 'axios'
import { getToken } from '../auth/tokenStorage'
import type { ApiErrorBody } from './types'

export const api = axios.create({ baseURL: import.meta.env.VITE_API_URL ?? '/api' })

let onSessionExpired: () => void = () => {}

/** Registers what happens when the API no longer accepts the current token. */
export function setSessionExpiredHandler(handler: () => void) {
  onSessionExpired = handler
}

api.interceptors.request.use((config) => {
  const token = getToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use(undefined, (error: unknown) => {
  // A late 401 of an older token must not end the session of a newer one.
  if (axios.isAxiosError(error) && error.response?.status === 401) {
    const token = getToken()
    if (token && error.config?.headers.Authorization === `Bearer ${token}`) onSessionExpired()
  }
  return Promise.reject(error)
})

const NETWORK_ERROR: ApiErrorBody = {
  code: 'network_error',
  message: 'The server cannot be reached. Check your connection and try again.',
}

const TIMEOUT_ERROR: ApiErrorBody = {
  code: 'timeout',
  message: 'The server did not answer in time. Please try again.',
}

const UNKNOWN_ERROR: ApiErrorBody = {
  code: 'unknown_error',
  message: 'Something went wrong. Please try again.',
}

export function toApiError(error: unknown): ApiErrorBody {
  if (!(error instanceof AxiosError)) return UNKNOWN_ERROR
  if (!error.response) return error.code === AxiosError.ECONNABORTED ? TIMEOUT_ERROR : NETWORK_ERROR
  const data = error.response.data as (Partial<ApiErrorBody> & { error?: Partial<ApiErrorBody> }) | undefined
  // The assistant service puts the same two fields inside "error".
  const body = data?.error ?? data
  if (body && typeof body.code === 'string' && typeof body.message === 'string') {
    return body as ApiErrorBody
  }
  return UNKNOWN_ERROR
}
