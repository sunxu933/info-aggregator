import axios from 'axios'

const api = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1',
  headers: {
    'Content-Type': 'application/json',
  },
  // 2026-07-04: 30s 太短，撞 docker 40s 重启窗口会被截断。改 90s 留 buffer
  timeout: 90000,
})

// 请求拦截器：自动注入 JWT token
api.interceptors.request.use(
  (config) => {
    // 跳过登录/注册接口本身
    const url = config.url || ''
    // 管理类接口（/admin/*、/source-discovery/*、/sources/manage/*）由后端
    // require_admin 保护：携带管理员角色的 JWT 即可。这里不要再附带
    // X-API-Key —— NEXT_PUBLIC_* 会被构建期内联进 JS bundle，等于把共享
    // 管理密钥公开给任何打开控制台的人。
    if (!url.includes('/auth/login') && !url.includes('/auth/register')) {
      const token = typeof window !== 'undefined' ? localStorage.getItem('access_token') : null
      if (token) {
        config.headers = config.headers || {}
        config.headers.Authorization = `Bearer ${token}`
      }
    }
    return config
  },
  (error) => {
    return Promise.reject(error)
  }
)

// 响应拦截器：401 时清除 token 并跳转登录页
// 防抖标志：多个请求同时 401 时只清除+跳转一次，避免级联触发
let isHandling401 = false

api.interceptors.response.use(
  (response) => response,
  (error) => {
    console.error('API Error:', error)
    // 401 未认证：清除登录态，跳转登录页（排除登录/注册页自身）
    if (error?.response?.status === 401 && typeof window !== 'undefined') {
      const path = window.location.pathname
      if (path !== '/login' && path !== '/register' && !isHandling401) {
        isHandling401 = true
        localStorage.removeItem('access_token')
        localStorage.removeItem('user')
        window.location.href = '/login'
        // 跳转去抖后必须复位标志：否则 isHandling401 永久为 true，
        // 之后的 401（如重新登录后 token 再过期）不会再触发登出跳转。
        // 同一瞬间的并发 401 仍由标志去重，1s 后复位无循环风险。
        setTimeout(() => {
          isHandling401 = false
        }, 1000)
      }
    }
    return Promise.reject(error)
  }
)

/**
 * The API client surface.
 *
 * Only the methods the console actually calls are kept. The previous version
 * exposed 75 methods while the UI used 28; every unused one was dead weight
 * that had to be hand-synced with the backend — which is exactly how the
 * `date` vs `score_date` drift slipped in and silently broke the date
 * switcher. Add a method here when a screen starts using it.
 */
export const apiClient = {
  // 领域相关
  domains: {
    list: (params?: any) => api.get('/domains/', { params }).then(r => r.data),
    get: (id: number) => api.get(`/domains/${id}`).then(r => r.data),
    create: (data: any) => api.post('/domains/', data).then(r => r.data),
    update: (id: number, data: any) => api.put(`/domains/${id}`, data).then(r => r.data),
    delete: (id: number) => api.delete(`/domains/${id}`).then(r => r.data),
    suggestKeywords: (data: { name: string; description?: string; count?: number }) =>
      api.post('/domains/suggest-keywords', data).then(r => r.data),
  },

  // 信源相关
  sources: {
    list: (params?: any) => api.get('/sources/', { params }).then(r => r.data),
    create: (data: any) => api.post('/sources/', data).then(r => r.data),
    update: (id: number, data: any) => api.put(`/sources/${id}`, data).then(r => r.data),
    delete: (id: number) => api.delete(`/sources/${id}`).then(r => r.data),
  },

  // 文章相关
  articles: {
    // 后端参数名是 score_date；用 date= 会被 FastAPI 静默丢弃，
    // 导致日期切换器完全失效（每次都返回同一批文章）。
    getTop20: (domainId?: number, date?: string) =>
      domainId
        ? api.get(`/articles/top20/${domainId}`, { params: { score_date: date } }).then(r => r.data)
        : api.get('/articles/top20', { params: { score_date: date } }).then(r => r.data),
  },

  // 政策相关（按地区/文种/发文机关查各地新政）
  policy: {
    documents: (params?: {
      domain_id?: number
      region?: string
      doc_type?: string
      authority?: string
      q?: string
      days?: number
      sort?: 'published_at' | 'score'
      skip?: number
      limit?: number
    }) => api.get('/policy/documents', { params }).then(r => r.data),
    facets: () => api.get('/policy/facets').then(r => r.data),
  },

  // 反馈相关
  feedback: {
    submit: (data: {
      article_id: number
      relevance_score: number
      quality_score: number
      notes?: string | null
    }): Promise<{
      id: number
      article_id: number
      relevance_score: number
      quality_score: number
      notes?: string | null
      hidden_from_top20: boolean
      created_at: string
      updated_at: string
    }> => api.post('/feedback/', data).then(r => r.data),
  },

  // 分析相关
  analytics: {
    getOverview: () => api.get('/analytics/overview').then(r => r.data),
  },

  // 任务相关
  tasks: {
    getStats: () => api.get('/tasks/stats').then(r => r.data),
    triggerDiscovery: (domainId: number) =>
      api.post('/tasks/trigger/discovery', null, { params: { domain_id: domainId } }).then(r => r.data),
    triggerFetch: (domainId: number) =>
      api.post('/tasks/trigger/fetch', null, { params: { domain_id: domainId } }).then(r => r.data),
    triggerScoring: (domainId: number) =>
      api.post('/tasks/trigger/scoring', null, { params: { domain_id: domainId } }).then(r => r.data),
  },

  // 管理后台相关
  admin: {
    triggerTop20: (domainId?: number, date?: string) =>
      api.post('/admin/tasks/top20', null, { params: { domain_id: domainId, date } }).then(r => r.data),
    resetStuckTasks: () => api.post('/admin/maintenance/reset-stuck-tasks').then(r => r.data),
  },

  // 内容消费相关（读者视角）
  content: {
    getItems: (params?: any) => api.get('/content/items', { params }).then(r => r.data),
    getTrending: (params?: any) => api.get('/content/trending', { params }).then(r => r.data),
    search: (params?: any) => api.get('/content/search', { params }).then(r => r.data),
  },

  // 监控相关
  monitor: {
    // 公开摘要（全局告警横幅用，无需登录）：不含内部指标明细
    getStatus: () => api.get('/monitor/status').then(r => r.data),
    // 完整指标明细（监控面板用，需要登录）
    getMetrics: () => api.get('/monitor/metrics').then(r => r.data),
    getHistory: (hours = 24, metric = undefined) =>
      api.get('/monitor/history', { params: { hours, metric } }).then(r => r.data),
    ackAlert: (id: number) => api.post(`/monitor/alerts/${id}/ack`).then(r => r.data),
  },

  auth: {
    login: (data: { username: string; password: string }) =>
      api.post('/auth/login', data).then(r => r.data),
    register: (data: { username: string; email: string; password: string }) =>
      api.post('/auth/register', data).then(r => r.data),
  },
}

export default apiClient
