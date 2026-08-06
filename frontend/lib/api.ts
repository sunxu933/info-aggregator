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
    // 管理类接口使用共享 API Key（后端 require_api_key），开发环境默认值
    if (url.includes('/admin/')) {
      config.headers = config.headers || {}
      config.headers['X-API-Key'] =
        process.env.NEXT_PUBLIC_ADMIN_API_KEY || 'change-this-api-key-in-production'
    }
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
      api.post('/tasks/trigger/discovery', null, { params: { domain_id: domainId } }).then(r => r.data),
    triggerFetch: (domainId: number) =>
      api.post('/tasks/trigger/fetch', null, { params: { domain_id: domainId } }).then(r => r.data),
    triggerScoring: (domainId: number) =>
      api.post('/tasks/trigger/scoring', null, { params: { domain_id: domainId } }).then(r => r.data),
  },

  // 管理后台相关
  admin: {
    getStats: () => api.get('/admin/stats').then(r => r.data),
    getDomainStats: () => api.get('/admin/stats/domains').then(r => r.data),
    getHealth: () => api.get('/admin/health').then(r => r.data),
    getConfig: () => api.get('/admin/config').then(r => r.data),
    getTaskSummary: () => api.get('/admin/tasks/summary').then(r => r.data),
    triggerDiscover: (domainId?: number) =>
      api.post('/admin/tasks/discover', null, { params: domainId ? { domain_id: domainId } : {} }).then(r => r.data),
    triggerFetch: (domainId?: number) =>
      api.post('/admin/tasks/fetch', null, { params: domainId ? { domain_id: domainId } : {} }).then(r => r.data),
    triggerScore: (domainId?: number) =>
      api.post('/admin/tasks/score', null, { params: domainId ? { domain_id: domainId } : {} }).then(r => r.data),
    triggerTop20: (domainId?: number, date?: string) =>
      api.post('/admin/tasks/top20', null, { params: { domain_id: domainId, date } }).then(r => r.data),
    resetStuckTasks: () => api.post('/admin/maintenance/reset-stuck-tasks').then(r => r.data),
  },

  // 内容消费相关（读者视角）
  content: {
    getItems: (params?: any) => api.get('/content/items', { params }).then(r => r.data),
    getItem: (articleId: number) => api.get(`/content/items/${articleId}`).then(r => r.data),
    getFeed: (domainId: number, params?: any) =>
      api.get(`/content/feed/${domainId}`, { params }).then(r => r.data),
    getTrending: (params?: any) => api.get('/content/trending', { params }).then(r => r.data),
    search: (params?: any) => api.get('/content/search', { params }).then(r => r.data),
    getOverviewStats: () => api.get('/content/stats/overview').then(r => r.data),
  },

  // 评分相关
  quality: {
    triggerScore: (domainId?: number, date?: string) =>
      api.post('/quality/score/trigger', { domain_id: domainId, date }).then(r => r.data),
    batchTrigger: (date?: string) =>
      api.post('/quality/score/batch-trigger', { date }).then(r => r.data),
    triggerStage1: (domainId: number) =>
      api.post(`/quality/score/stage1/${domainId}`).then(r => r.data),
    getScores: (domainId: number, params?: any) =>
      api.get(`/quality/scores/${domainId}`, { params }).then(r => r.data),
    getArticleScore: (articleId: number) =>
      api.get(`/quality/scores/article/${articleId}`).then(r => r.data),
    getStats: (domainId: number) => api.get(`/quality/stats/${domainId}`).then(r => r.data),
    getUnscored: (domainId: number, params?: any) =>
      api.get(`/quality/unscored/${domainId}`, { params }).then(r => r.data),
    getFeedback: (domainId: number, params?: any) =>
      api.get(`/quality/feedback/${domainId}`, { params }).then(r => r.data),
  },

  // 信源发现相关
  sourceDiscovery: {
    trigger: (domainId: number) =>
      api.post(`/source-discovery/discoveries/trigger/${domainId}`).then(r => r.data),
    list: (params?: any) => api.get('/source-discovery/discoveries', { params }).then(r => r.data),
    get: (discoveryId: number) =>
      api.get(`/source-discovery/discoveries/${discoveryId}`).then(r => r.data),
    promote: (discoveryId: number) =>
      api.post(`/source-discovery/discoveries/${discoveryId}/promote`).then(r => r.data),
    reject: (discoveryId: number) =>
      api.post(`/source-discovery/discoveries/${discoveryId}/reject`).then(r => r.data),
    validate: (discoveryId: number) =>
      api.post(`/source-discovery/discoveries/${discoveryId}/validate`).then(r => r.data),
    getStats: (domainId: number) =>
      api.get(`/source-discovery/discoveries/stats/${domainId}`).then(r => r.data),
  },

  // 信源管理相关（批量配置/健康检查/清理）
  sourceManagement: {
    batchCreate: (data: any) => api.post('/sources/manage/batch', data).then(r => r.data),
    healthCheck: (params?: any) =>
      api.get('/sources/manage/health-check', { params }).then(r => r.data),
    updateConfig: (sourceId: number, config: any) =>
      api.post(`/sources/manage/${sourceId}/config`, config).then(r => r.data),
    getInactive: (params?: any) =>
      api.get('/sources/manage/inactive', { params }).then(r => r.data),
    cleanup: (data?: any) => api.post('/sources/manage/cleanup', data).then(r => r.data),
    getStatsByType: () => api.get('/sources/manage/stats/by-type').then(r => r.data),
  },

  // 认证相关
  // 监控相关
  monitor: {
    getStatus: () => api.get('/monitor/status').then(r => r.data),
    getHistory: (hours = 24, metric = undefined) =>
      api.get('/monitor/history', { params: { hours, metric } }).then(r => r.data),
    getAlerts: (status = undefined) =>
      api.get('/monitor/alerts', { params: { status } }).then(r => r.data),
    ackAlert: (id: number) => api.post(`/monitor/alerts/${id}/ack`).then(r => r.data),
  },

  auth: {
    login: (data: { username: string; password: string }) =>
      api.post('/auth/login', data).then(r => r.data),
    register: (data: { username: string; email: string; password: string }) =>
      api.post('/auth/register', data).then(r => r.data),
    me: () => api.get('/auth/me').then(r => r.data),
  },
}

export default apiClient
