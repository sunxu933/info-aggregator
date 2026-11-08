import Taro from '@tarojs/taro'
import type { User } from '../types/api'

const TOKEN_KEY = 'info-aggregator.access-token'
const USER_KEY = 'info-aggregator.user'
const AUTH_METHOD_KEY = 'info-aggregator.auth-method'

export type AuthMethod = 'password' | 'wechat'

function read<T>(key: string): T | null {
  try {
    return Taro.getStorageSync<T>(key) || null
  } catch {
    return null
  }
}

function write<T>(key: string, value: T): void {
  try {
    Taro.setStorageSync(key, value)
  } catch {
    // Storage quota/private mode errors must not expose credentials in logs.
  }
}

export function getAccessToken(): string {
  return read<string>(TOKEN_KEY) || ''
}

export function getStoredUser(): User | null {
  return read<User>(USER_KEY)
}

export function getAuthMethod(): AuthMethod | null {
  return read<AuthMethod>(AUTH_METHOD_KEY)
}

export function saveSession(token: string, user: User, method: AuthMethod): void {
  write(TOKEN_KEY, token)
  write(USER_KEY, user)
  write(AUTH_METHOD_KEY, method)
}

export function saveUser(user: User): void {
  write(USER_KEY, user)
}

export function clearSession(): void {
  for (const key of [TOKEN_KEY, USER_KEY, AUTH_METHOD_KEY]) {
    try {
      Taro.removeStorageSync(key)
    } catch {
      // Best-effort local logout; in-memory state is still cleared by the caller.
    }
  }
}

export interface CacheEnvelope<T> {
  savedAt: string
  data: T
}

export function readCache<T>(key: string): CacheEnvelope<T> | null {
  return read<CacheEnvelope<T>>(`info-aggregator.cache.${key}`)
}

export function writeCache<T>(key: string, data: T): CacheEnvelope<T> {
  const envelope = { savedAt: new Date().toISOString(), data }
  write(`info-aggregator.cache.${key}`, envelope)
  return envelope
}
