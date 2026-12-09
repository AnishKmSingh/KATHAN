import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '@/lib/api'
import type { TokenResponse, User } from '@/types/api'

interface AuthState {
  user: User | null
  ready: boolean
  login: (email: string, password: string) => Promise<void>
  demoLogin: () => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [ready, setReady] = useState(false)

  const clear = useCallback(() => {
    tokenStore.clear()
    setUser(null)
  }, [])

  useEffect(() => {
    setUnauthorizedHandler(clear)
    if (!tokenStore.get()) {
      setReady(true)
      return
    }
    api
      .get<User>('/auth/me')
      .then((r) => setUser(r.data))
      .catch(clear)
      .finally(() => setReady(true))
  }, [clear])

  const accept = (data: TokenResponse) => {
    tokenStore.set(data.access_token)
    setUser(data.user)
  }

  const value = useMemo<AuthState>(
    () => ({
      user,
      ready,
      login: async (email, password) => accept((await api.post<TokenResponse>('/auth/login', { email, password })).data),
      demoLogin: async () => accept((await api.post<TokenResponse>('/auth/demo')).data),
      logout: async () => {
        try {
          await api.post('/auth/logout')
        } finally {
          clear()
        }
      },
    }),
    [user, ready, clear],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
