'use client'

import * as React from 'react'
import apiClient from '@/lib/api'

export interface AuthUser {
  id: string
  username: string
  email: string
  role: string
}

interface AuthState {
  user: AuthUser | null
  loading: boolean
}

interface AuthContextValue extends AuthState {
  login: (user: AuthUser) => void
  logout: () => Promise<void>
}

const AuthContext = React.createContext<AuthContextValue | undefined>(undefined)

/**
 * 2026-11-06 cookie 会话迁移:
 *
 * JWT 改由后端以 HttpOnly cookie 下发 —— 浏览器端不再持有任何可被 JS
 * 读取的 token, 注入脚本的 XSS 爆炸半径不再覆盖「窃取登录凭证」
 * (原 localStorage 方案的诊断 A1)。前端只缓存非敏感的用户资料用于即时
 * 渲染; 登录态的真实性以 /auth/me 对后端会话 cookie 的校验为准。
 */

/** 非敏感用户资料的本地缓存键 (不含任何凭证) */
const USER_KEY = 'user'

function readCachedUser(): AuthUser | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = localStorage.getItem(USER_KEY)
    return raw ? (JSON.parse(raw) as AuthUser) : null
  } catch {
    // JSON 解析失败，清理脏数据
    localStorage.removeItem(USER_KEY)
    return null
  }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = React.useState<AuthState>({
    user: null,
    loading: true,
  })

  // 初次加载: 先用缓存资料即时渲染, 再向后端校验会话 cookie —— cookie 过期
  // 或被清除时回退到未登录 (原 token+exp 校验方案随之退役)。
  React.useEffect(() => {
    let cancelled = false
    const cached = readCachedUser()
    if (cached) {
      React.startTransition(() => setState({ user: cached, loading: false }))
    }
    apiClient.auth
      .me()
      .then((user: AuthUser) => {
        if (!cancelled) {
          localStorage.setItem(USER_KEY, JSON.stringify(user))
          setState({ user, loading: false })
        }
      })
      .catch((err: unknown) => {
        // 仅 401 (会话确实不存在/过期) 清缓存回退未登录;
        // 网络失败等场景保留缓存登录态 —— 离线容错, 后续真实请求的
        // 401 拦截器仍会统一跳登录页
        const status = (err as { response?: { status?: number } })?.response?.status
        if (!cancelled && status === 401) {
          localStorage.removeItem(USER_KEY)
          setState({ user: null, loading: false })
        } else if (!cancelled) {
          setState((prev) => ({ ...prev, loading: false }))
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  const login = React.useCallback((user: AuthUser) => {
    localStorage.setItem(USER_KEY, JSON.stringify(user))
    setState({ user, loading: false })
  }, [])

  const logout = React.useCallback(async () => {
    try {
      await apiClient.auth.logout()
    } finally {
      localStorage.removeItem(USER_KEY)
      setState({ user: null, loading: false })
    }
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
