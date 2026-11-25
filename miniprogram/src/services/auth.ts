import Taro from '@tarojs/taro'
import type { AuthResponse, User } from '../types/api'
import { request, setUnauthorizedHandler } from './request'
import {
  clearSession,
  getAccessToken,
  getAuthMethod,
  getStoredUser,
  saveSession,
  saveUser,
  type AuthMethod
} from './storage'

function persist(response: AuthResponse, method: AuthMethod): User {
  saveSession(response.access_token, response.user, method)
  return response.user
}

export async function loginWithPassword(username: string, password: string): Promise<User> {
  const response = await request<AuthResponse>({
    path: '/auth/login',
    method: 'POST',
    data: { username: username.trim(), password },
    auth: false,
    retryOnUnauthorized: false
  })
  return persist(response, 'password')
}

export async function loginWithWechat(): Promise<User> {
  const login = await Taro.login()
  if (!login.code) throw new Error('未获取到微信登录凭证，请重试')
  const response = await request<AuthResponse>({
    path: '/auth/wechat',
    method: 'POST',
    data: { code: login.code },
    auth: false,
    retryOnUnauthorized: false
  })
  return persist(response, 'wechat')
}

/**
 * 把微信身份绑到当前已登录的账号（需先用密码登录）。
 * 绑定后这台手机上的静默微信登录会落回同一账号。服务端不再允许
 * 未认证的请求把 openid 挂到任何既有账号上。
 */
export async function bindWechat(): Promise<User> {
  const login = await Taro.login()
  if (!login.code) throw new Error('未获取到微信登录凭证，请重试')
  const response = await request<AuthResponse>({
    path: '/auth/wechat/bind',
    method: 'POST',
    data: { code: login.code },
    retryOnUnauthorized: false
  })
  return persist(response, 'wechat')
}

export async function getCurrentUser(): Promise<User> {
  const user = await request<User>({ path: '/auth/me' })
  saveUser(user)
  return user
}

export async function ensureSession(): Promise<User> {
  if (getAccessToken()) return getCurrentUser()
  return loginWithWechat()
}

export function redirectToLogin(): void {
  const pages = Taro.getCurrentPages()
  if (pages[pages.length - 1]?.route === 'pages/login/index') return
  Taro.reLaunch({ url: '/pages/login/index' })
}

export async function logout(): Promise<void> {
  try {
    await request({ path: '/auth/logout', method: 'POST', auth: false, retryOnUnauthorized: false })
  } catch {
    // Local logout must still complete when the service is offline.
  } finally {
    clearSession()
  }
}

setUnauthorizedHandler(async () => {
  if (getAuthMethod() !== 'wechat') return false
  try {
    await loginWithWechat()
    return true
  } catch {
    clearSession()
    return false
  }
})

export { getAuthMethod, getStoredUser }
