import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import * as authApi from '../api/auth'
import { setSessionExpiredHandler } from '../api/client'
import type { User } from '../api/types'
import { AuthContext, type AuthContextValue, type AuthStatus } from './AuthContext'
import { clearToken, getToken, saveToken } from './tokenStorage'

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [user, setUser] = useState<User | null>(null)
  const [status, setStatus] = useState<AuthStatus>(() => (getToken() ? 'loading' : 'signedOut'))
  const [endReason, setEndReason] = useState<AuthContextValue['endReason']>(null)

  const endSession = useCallback(
    (reason: 'expired' | 'signedOut') => {
      clearToken()
      queryClient.clear()
      setUser(null)
      setStatus('signedOut')
      setEndReason(reason)
    },
    [queryClient],
  )

  const startSession = useCallback((current: User) => {
    setUser(current)
    setStatus('signedIn')
    setEndReason(null)
    return current
  }, [])

  const refreshUser = useCallback(
    async () => startSession(await authApi.fetchCurrentUser()),
    [startSession],
  )

  useEffect(() => {
    setSessionExpiredHandler(() => endSession('expired'))
    return () => setSessionExpiredHandler(() => {})
  }, [endSession])

  useEffect(() => {
    if (!getToken()) return
    authApi.fetchCurrentUser().then(startSession, () => {
      // A refused token has already ended the session; any other failure can be retried.
      if (getToken()) setStatus('error')
    })
  }, [startSession])

  const signIn = useCallback(
    async (email: string, password: string, remember: boolean) => {
      const token = await authApi.login(email, password)
      saveToken(token, remember)
      try {
        return await refreshUser()
      } catch (error) {
        clearToken()
        throw error
      }
    },
    [refreshUser],
  )

  const signOut = useCallback(() => endSession('signedOut'), [endSession])

  const value = useMemo(
    () => ({ status, user, endReason, signIn, signOut, refreshUser }),
    [status, user, endReason, signIn, signOut, refreshUser],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
