import { createContext, useContext } from 'react'
import type { User } from '../api/types'

export type AuthStatus = 'loading' | 'error' | 'signedOut' | 'signedIn'

export interface AuthContextValue {
  status: AuthStatus
  user: User | null
  /** Why the last session ended; null before the first sign-in. */
  endReason: 'expired' | 'signedOut' | null
  signIn: (email: string, password: string, remember: boolean) => Promise<User>
  signOut: () => void
  /** Loads the user again, for example after a team was created. */
  refreshUser: () => Promise<User>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth must be used inside AuthProvider')
  return value
}
