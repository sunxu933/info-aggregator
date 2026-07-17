'use client'

import * as React from 'react'

export interface AuthUser {
  id: string
  username: string
  email: string
  role: string
}

interface AuthState {
  user: AuthUser | null
  token: string | null
  loading: boolean
}

interface AuthContextValue extends AuthState {
  login: (token: string, user: AuthUser) => void
  logout: () => void
}

const AuthContext = React.createContext<AuthContextValue | undefined>(undefined)

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = React.useState<AuthState>({
    user: null,
    token: null,
    loading: true,
  })

  // 初次加载：从 localStorage 恢复登录态
  React.useEffect(() => {
    const token = localStorage.getItem('access_token')
    const userStr = localStorage.getItem('user')
    if (token && userStr) {
      try {
        const user = JSON.parse(userStr) as AuthUser
        setState({ user, token, loading: false })
        return
      } catch {
        // JSON 解析失败，清理脏数据
        localStorage.removeItem('access_token')
        localStorage.removeItem('user')
      }
    }
    setState({ user: null, token: null, loading: false })
  }, [])

  const login = React.useCallback((token: string, user: AuthUser) => {
    localStorage.setItem('access_token', token)
    localStorage.setItem('user', JSON.stringify(user))
    setState({ user, token, loading: false })
  }, [])

  const logout = React.useCallback(() => {
    localStorage.removeItem('access_token')
    localStorage.removeItem('user')
    setState({ user: null, token: null, loading: false })
  }, [])

  const value = React.useMemo<AuthContextValue>(
    () => ({ ...state, login, logout }),
    [state, login, logout]
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext)
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return ctx
}