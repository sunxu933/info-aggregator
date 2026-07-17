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
api.interceptors.response.use(
  (response) => response,
  (error) => {
    console.error('API Error:', error)
    // 401 未认证：清除登录态，跳转登录页（排除登录/注册页自身）
    if (error?.response?.status === 401 && typeof window !== 'undefined') {
      const path = window.location.pathname
      if (path !== '/login' && path !== '/register') {
        localStorage.removeItem('access_token')
        localStorage.removeItem('user')
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  }
)

export const apiClient = {
  // 领域相关
  domains: {
    list: (params?: any) => api.get('/domains/', { params }).then(r => r.data),
    get: (id: number) => api.get(`/domains/${id}`).then(r => r.data),
    create: (data: any) => api.post('/domains/', data).then(r => r.data),
    update: (id: number, data: any) => api.put(`/domains/${id}`, data).then(r => r.data),
    delete: (id: number) => api.delete(`/domains/${id}`).then(r => r.data),
    triggerDiscovery: (id: number) => api.post(`/domains/${id}/discover`).then(r => r.data),
    fetchAll: (id: number) => api.post(`/domains/${id}/fetch`).then(r => r.data),
    getStats: (id: number) => api.get(`/domains/${id}/stats`).then(r => r.data),
    suggestKeywords: (data: { name: string; description?: string; count?: number }) =>
      api.post('/domains/suggest-keywords', data).then(r => r.data),
  },

  // 信源相关
  sources: {
    list: (params?: any) => api.get('/sources/', { params }).then(r => r.data),
    get: (id: number) => api.get(`/sources/${id}`).then(r => r.data),
    create: (data: any) => api.post('/sources/', data).then(r => r.data),
    update: (id: number, data: any) => api.put(`/sources/${id}`, data).then(r => r.data),
    delete: (id: number) => api.delete(`/sources/${id}`).then(r => r.data),
    triggerFetch: (id: number) => api.post(`/sources/${id}/fetch`).then(r => r.data),
    triggerEvaluation: (id: number) => api.post(`/sources/${id}/evaluate`).then(r => r.data),
  },

  // 文章相关
  articles: {
    list: (params?: any) => api.get('/articles/', { params }).then(r => r.data),
    get: (id: number) => api.get(`/articles/${id}`).then(r => r.data),
    getTop20: (domainId?: number, date?: string) =>
      domainId
        ? api.get(`/articles/top20/${domainId}`, { params: { date } }).then(r => r.data)
        : api.get('/articles/top20', { params: { date } }).then(r => r.data),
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
    getByArticle: (articleId: number) => api.get(`/feedback/article/${articleId}`).then(r => r.data),
  },

  // 分析相关
  analytics: {
    getOverview: () => api.get('/analytics/overview').then(r => r.data),
    getDomainStats: (domainId: number, params?: any) =>
      api.get(`/analytics/domains/${domainId}`, { params }).then(r => r.data),
  },

  // 任务相关
  tasks: {
    list: (params?: any) => api.get('/tasks/', { params }).then(r => r.data),
    get: (id: number) => api.get(`/tasks/${id}`).then(r => r.data),
    getStats: () => api.get('/tasks/stats').then(r => r.data),
    triggerDiscovery: (domainId: number) =>
      api.post('/tasks/trigger/discovery', { domain_id: domainId }).then(r => r.data),
    triggerFetch: (domainId: number) =>
      api.post('/tasks/trigger/fetch', { domain_id: domainId }).then(r => r.data),
    triggerScoring: (domainId: number) =>
      api.post('/tasks/trigger/scoring', { domain_id: domainId }).then(r => r.data),
  },

  // 认证相关
  auth: {
    login: (data: { username: string; password: string }) =>
      api.post('/auth/login', data).then(r => r.data),
    register: (data: { username: string; email: string; password: string }) =>
      api.post('/auth/register', data).then(r => r.data),
    me: () => api.get('/auth/me').then(r => r.data),
  },
}

export default apiClient
