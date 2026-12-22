import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, setUnauthorizedHandler, tokenStore } from '@/lib/api'
import type { OtpChallenge, SignupDetails, TokenResponse, User } from '@/types/api'

interface AuthState {
  user: User | null
  ready: boolean
  canCreate: boolean
  /** Email a sign-up code for a new investigator account. */
  requestSignupCode: (details: SignupDetails) => Promise<OtpChallenge>
  /** Email a sign-in code to an existing investigator (by Investigator ID or email). */
  requestLoginCode: (identifier: string) => Promise<OtpChallenge>
  /** Check the code; on success the investigator is signed in. Returns the investigator. */
  verifyCode: (challengeId: string, code: string) => Promise<User>
  /** Sign in with an Investigator ID or email and a password. */
  loginWithPassword: (identifier: string, password: string) => Promise<void>
  /** Email a code that allows choosing a new password. */
  requestResetCode: (identifier: string) => Promise<OtpChallenge>
  /** Check the reset code and set the new password; signs in. */
  resetPassword: (challengeId: string, code: string, newPassword: string) => Promise<void>
  /** Set a first password or change it. Other devices are signed out; this one stays signed in. */
  changePassword: (currentPassword: string | null, newPassword: string) => Promise<void>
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

  useEffect(() => {
    if (!user) return
    const refresh = async () => {
      if (document.hidden) return
      const token = tokenStore.get()
      try {
        const { data } = await api.get<User>('/auth/me')
        if (token && token === tokenStore.get() && data.id === user.id) setUser(data)
      } catch { /* The API client handles expired sessions. */ }
    }
    window.addEventListener('focus', refresh)
    const timer = window.setInterval(refresh, 60000)
    return () => {
      window.removeEventListener('focus', refresh)
      window.clearInterval(timer)
    }
  }, [user])

  const accept = (data: TokenResponse) => {
    tokenStore.set(data.access_token)
    setUser(data.user)
    return data.user
  }

  const value = useMemo<AuthState>(
    () => ({
      user,
      ready,
      canCreate: user?.posting_status === 'legacy' || user?.posting_status === 'verified',
      requestSignupCode: async (details) => (await api.post<OtpChallenge>('/auth/signup/request-otp', details)).data,
      requestLoginCode: async (identifier) => (await api.post<OtpChallenge>('/auth/login/request-otp', { identifier })).data,
      verifyCode: async (challengeId, code) =>
        accept((await api.post<TokenResponse>('/auth/verify-otp', { challenge_id: challengeId, code })).data),
      loginWithPassword: async (identifier, password) => {
        accept((await api.post<TokenResponse>('/auth/login', { identifier, password })).data)
      },
      requestResetCode: async (identifier) => (await api.post<OtpChallenge>('/auth/password/request-reset', { identifier })).data,
      resetPassword: async (challengeId, code, newPassword) => {
        accept((await api.post<TokenResponse>('/auth/password/reset', { challenge_id: challengeId, code, new_password: newPassword })).data)
      },
      changePassword: async (currentPassword, newPassword) => {
        accept((await api.post<TokenResponse>('/auth/password', { current_password: currentPassword, new_password: newPassword })).data)
      },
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
