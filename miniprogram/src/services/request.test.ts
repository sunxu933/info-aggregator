import { beforeEach, describe, expect, it, vi } from 'vitest'

// vi.mock 的工厂会被提升到文件顶部, 所以 mock 函数必须用 vi.hoisted 一起提升
const h = vi.hoisted(() => ({
  callContainer: vi.fn(),
  taroRequest: vi.fn(),
  getStorageSync: vi.fn(),
  setStorageSync: vi.fn(),
  removeStorageSync: vi.fn(),
  clearSession: vi.fn()
}))

vi.mock('@tarojs/taro', () => ({
  default: {
    cloud: { callContainer: h.callContainer },
    request: h.taroRequest,
    getStorageSync: h.getStorageSync,
    setStorageSync: h.setStorageSync,
    removeStorageSync: h.removeStorageSync,
    login: vi.fn()
  }
}))

vi.mock('./config', () => ({
  API_BASE_URL: 'https://example.test/api/v1',
  CLOUD_ENV: 'prod-test',
  CLOUD_SERVICE: 'info-api',
  REQUEST_TIMEOUT: 60000
}))

vi.mock('./storage', () => ({
  getAccessToken: () => '',
  clearSession: () => h.clearSession()
}))

import { request } from './request'

describe('request — 云托管通道', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    h.callContainer.mockResolvedValue({ statusCode: 200, data: { ok: true } })
  })

  it('必须带 X-WX-SERVICE 头 —— 缺这个头接入层路由不到服务, 返回 404 空响应体', async () => {
    await request({ path: '/content/items' })

    expect(h.callContainer).toHaveBeenCalledTimes(1)
    const options = h.callContainer.mock.calls[0][0]
    expect(options.header['X-WX-SERVICE']).toBe('info-api')
    expect(options.config.env).toBe('prod-test')
  })

  it('容器内 FastAPI 挂 /api/v1 前缀, 路径要带上', async () => {
    await request({ path: '/content/items' })
    expect(h.callContainer.mock.calls[0][0].path).toBe('/api/v1/content/items')
  })

  it('query 参数要编码进路径', async () => {
    await request({ path: '/content/items', query: { domain_id: 9, skip: 0, empty: '' } })
    expect(h.callContainer.mock.calls[0][0].path).toBe('/api/v1/content/items?domain_id=9&skip=0')
  })

  it('走 callContainer 时不调用 Taro.request', async () => {
    await request({ path: '/content/items' })
    expect(h.taroRequest).not.toHaveBeenCalled()
  })
})

describe('request — 错误处理', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('401 清除登录态并抛出 ApiError', async () => {
    h.callContainer.mockResolvedValue({ statusCode: 401, data: { detail: '登录态过期' } })

    await expect(request({ path: '/content/items' })).rejects.toMatchObject({
      status: 401,
      code: 'HTTP_401'
    })
    expect(h.clearSession).toHaveBeenCalled()
  })

  it('网络异常统一成 NETWORK_ERROR', async () => {
    h.callContainer.mockRejectedValue(new Error('boom'))

    await expect(request({ path: '/content/items' })).rejects.toMatchObject({
      code: 'NETWORK_ERROR'
    })
    expect(h.clearSession).not.toHaveBeenCalled()
  })
})
