import Taro from '@tarojs/taro'
import { API_BASE_URL, CLOUD_ENV, CLOUD_SERVICE, REQUEST_TIMEOUT } from './config'
import { clearSession, getAccessToken } from './storage'

type QueryValue = string | number | boolean | null | undefined

export interface RequestOptions {
  path: string
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  query?: Record<string, QueryValue>
  data?: unknown
  auth?: boolean
  retryOnUnauthorized?: boolean
}

export class ApiError extends Error {
  status: number
  code: string
  details?: unknown

  constructor(message: string, status = 0, code = 'REQUEST_FAILED', details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

type UnauthorizedHandler = () => Promise<boolean>
let unauthorizedHandler: UnauthorizedHandler | null = null

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const params = Object.entries(query || {})
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
  return `${API_BASE_URL}${normalizedPath}${params.length ? `?${params.join('&')}` : ''}`
}

/** 云托管模式路径: 容器内 FastAPI 固定挂载 /api/v1 前缀 */
function buildCloudPath(path: string, query?: RequestOptions['query']): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`
  const params = Object.entries(query || {})
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
  return `/api/v1${normalizedPath}${params.length ? `?${params.join('&')}` : ''}`
}

function errorFromResponse(status: number, payload: unknown): ApiError {
  const data = (payload && typeof payload === 'object' ? payload : {}) as Record<string, unknown>
  const detail = data.detail
  let message = ''
  if (typeof detail === 'string') message = detail
  if (Array.isArray(detail)) {
    message = detail.map((item) => {
      if (item && typeof item === 'object' && 'msg' in item) return String(item.msg)
      return String(item)
    }).join('；')
  }
  if (!message && typeof data.error === 'string') message = data.error
  const fallbacks: Record<number, string> = {
    400: '请求参数不正确',
    401: '登录状态已失效，请重新登录',
    403: '当前账号无权访问此内容',
    404: '内容不存在或已被移除',
    409: '操作与现有数据冲突',
    422: '提交的信息未通过校验',
    429: '操作过于频繁，请稍后再试',
    500: '服务暂时异常，请稍后重试',
    502: '上游服务暂时不可用',
    503: '服务尚未就绪，请稍后重试'
  }
  return new ApiError(message || fallbacks[status] || `请求失败（HTTP ${status}）`, status, `HTTP_${status}`, detail)
}

export async function request<T>(options: RequestOptions): Promise<T> {
  const {
    path,
    method = 'GET',
    query,
    data,
    auth = true,
    retryOnUnauthorized = true
  } = options
  const token = auth ? getAccessToken() : ''
  const header: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) header.Authorization = `Bearer ${token}`

  // callContainer 与 Taro.request 的结果形状取交集 (statusCode + data)
  type HttpResponse = { statusCode: number; data: Taro.request.SuccessCallbackResult['data'] }
  let response: HttpResponse
  try {
    if (CLOUD_ENV) {
      // 微信云托管通道: callContainer 内网直达容器, 免域名/免证书/免备案。
      // X-WX-SERVICE 必带: 接入层按此头路由到服务, 缺失时返回 404 空响应体。
      response = await Taro.cloud.callContainer({
        config: { env: CLOUD_ENV },
        path: buildCloudPath(path, query),
        method,
        header: { ...header, 'X-WX-SERVICE': CLOUD_SERVICE },
        data: data as never,
        timeout: REQUEST_TIMEOUT
      })
    } else {
      response = await Taro.request({
        url: buildUrl(path, query),
        method,
        data: data as never,
        header,
        timeout: REQUEST_TIMEOUT,
        dataType: 'json'
      })
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : ''
    const networkMessage = message.includes('timeout')
      ? '连接服务超时，请检查网络后重试'
      : CLOUD_ENV
        ? '无法连接云托管服务，请检查云环境 ID 与服务状态'
        : '无法连接服务，请检查网络、API 地址与合法域名配置'
    throw new ApiError(networkMessage, 0, 'NETWORK_ERROR', message)
  }

  if (response.statusCode >= 200 && response.statusCode < 300) {
    return response.data as T
  }

  if (response.statusCode === 401 && auth && retryOnUnauthorized && unauthorizedHandler) {
    const renewed = await unauthorizedHandler()
    if (renewed) {
      return request<T>({ ...options, retryOnUnauthorized: false })
    }
  }
  if (response.statusCode === 401 && auth) clearSession()
  throw errorFromResponse(response.statusCode, response.data)
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请稍后重试'
}
