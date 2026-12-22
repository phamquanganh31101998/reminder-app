import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api, loadTokens, saveTokens, setUnauthorizedHandler, type User } from './api'
import { AuthContext } from './auth-context.ts'
import { deviceTimezone } from './util.ts'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(() => loadTokens() !== null)

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null))
    if (!loadTokens()) return
    // Mở lại app: còn token từ lần trước thì vào thẳng, khỏi đăng nhập lại.
    api
      .me()
      .then(setUser)
      .catch(() => saveTokens(null))
      .finally(() => setLoading(false))
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    saveTokens(await api.login(email, password))
    setUser(await api.me())
  }, [])

  const register = useCallback(
    async (email: string, password: string) => {
      await api.register(email, password, deviceTimezone())
      await login(email, password)
    },
    [login],
  )

  const refreshUser = useCallback(async () => setUser(await api.me()), [])

  const logout = useCallback(async () => {
    const tokens = loadTokens()
    if (tokens) await api.logout(tokens.refresh_token).catch(() => {})
    saveTokens(null)
    setUser(null)
  }, [])

  return (
    <AuthContext.Provider value={{ user, loading, login, register, refreshUser, logout }}>
      {children}
    </AuthContext.Provider>
  )
}
