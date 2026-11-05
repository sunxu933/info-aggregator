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

/**
 * 校验 JWT 是否过期：解码 payload 取 exp（Unix 秒）与当前时间比较，
 * 预留 30s 余量以吸收少量时钟偏差；token 结构非法或解析失败一律按过期处理。
 */
function isTokenExpired(token: string): boolean {
  try {
    const payloadPart = token.split('.')[1]
    if (!payloadPart) return true
    // JWT 用 base64url 编码，atob 只认标准 base64：换回 +/ 并补齐 padding
    const base64 = payloadPart.replace(/-/g, '+').replace(/_/g, '/')
    const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4)
    const payload = JSON.parse(atob(padded)) as { exp?: unknown }
    if (typeof payload.exp !== 'number') return true
    return payload.exp <= Date.now() / 1000 + 30
  } catch {
    return true
  }
}

/** 过期 token 不能留在登录态：清掉 storage 并回退到未登录 */
function clearAuthStorage() {
  localStorage.removeItem('access_token')
  localStorage.removeItem('user')
}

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
    if (token && isTokenExpired(token)) {
      // 过期 token 不能让 UI 误显示已登录：清除并视为未登录
      clearAuthStorage()
      setState({ user: null, token: null, loading: false })
      return
    }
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
    if (isTokenExpired(token)) {
      // 收到过期的 token：不写入登录态
      clearAuthStorage()
      setState({ user: null, token: null, loading: false })
      return
    }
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