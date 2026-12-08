import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api, ApiError, loadTokens, saveTokens, setUnauthorizedHandler, type User } from './api'
import { AuthContext } from './auth-context.ts'


export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(() => loadTokens() !== null)

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null))
    if (!loadTokens()) return
    // Có token từ lần trước → hỏi backend xem còn hợp lệ và còn là admin không.
    api
      .me()
      .then((me) => (me.role === 'admin' ? setUser(me) : saveTokens(null)))
      .catch(() => saveTokens(null))
      .finally(() => setLoading(false))
  }, [])

  const login = useCallback(async (email: string, password: string) => {
    saveTokens(await api.login(email, password))
    const me = await api.me()
    if (me.role !== 'admin') {
      await api.logout(loadTokens()!.refresh_token).catch(() => {})
      saveTokens(null)
      throw new ApiError(403, 'Tài khoản này không phải admin')
    }
    setUser(me)
  }, [])

  const logout = useCallback(async () => {
    const tokens = loadTokens()
    if (tokens) await api.logout(tokens.refresh_token).catch(() => {})
    saveTokens(null)
    setUser(null)
  }, [])

  return (
    <AuthContext.Provider value={{ user, loading, login, logout }}>{children}</AuthContext.Provider>
  )
}
