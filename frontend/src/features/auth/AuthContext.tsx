import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '@/lib/api'
import type { OtpChallenge, SignupDetails, TokenResponse, User } from '@/types/api'

interface AuthState {
  user: User | null
  ready: boolean
  /** Email a sign-up code for a new investigator account. */
  requestSignupCode: (details: SignupDetails) => Promise<OtpChallenge>
  /** Email a sign-in code to an existing investigator (by Investigator ID or email). */
  requestLoginCode: (identifier: string) => Promise<OtpChallenge>
  /** Check the code; on success the investigator is signed in. */
  verifyCode: (challengeId: string, code: string) => Promise<void>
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
      requestSignupCode: async (details) => (await api.post<OtpChallenge>('/auth/signup/request-otp', details)).data,
      requestLoginCode: async (identifier) => (await api.post<OtpChallenge>('/auth/login/request-otp', { identifier })).data,
      verifyCode: async (challengeId, code) =>
        accept((await api.post<TokenResponse>('/auth/verify-otp', { challenge_id: challengeId, code })).data),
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
