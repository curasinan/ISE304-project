import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import axios from 'axios'
import { useState, type ReactNode } from 'react'
import { AuthProvider } from './auth/AuthProvider'
import { TeamProvider } from './auth/TeamProvider'

function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 60_000,
        // The API answered, so asking again gives the same error; only lost connections are retried.
        retry: (count, error) => count < 2 && axios.isAxiosError(error) && !error.response,
      },
    },
  })
}

export function AppProviders({ children }: { children: ReactNode }) {
  const [queryClient] = useState(createQueryClient)
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <TeamProvider>{children}</TeamProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}
