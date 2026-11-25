import type {
  Article,
  Domain,
  DomainUpdatePayload,
  FeedbackResult,
  InterestRecommendations,
  InterestAcceptPayload,
  InterestSuggestion,
  KeywordSuggestionResult,
  ManagedSource,
  PageResult,
  PolicyFacets,
  SourceUpdatePayload,
  Top20Response
} from '../types/api'
import { PAGE_SIZE } from './config'
import { request } from './request'

export const api = {
  domains: {
    list: () => request<PageResult<Domain>>({
      path: '/domains/',
      query: { status: 'active', skip: 0, limit: 100 }
    }),
    /** 领域管理: 全量列表(含停用) */
    listAll: () => request<PageResult<Domain>>({
      path: '/domains/',
      query: { skip: 0, limit: 100 }
    }),
    get: (id: number) => request<Domain>({ path: `/domains/${id}` }),
    update: (id: number, payload: DomainUpdatePayload) => request<Domain>({
      path: `/domains/${id}`,
      method: 'PUT',
      data: payload
    }),
    remove: (id: number) => request<void>({ path: `/domains/${id}`, method: 'DELETE' }),
    /** 触发信源自动发现 (后台任务, 约 1~2 小时出内容) */
    discover: (id: number) => request<{ task_id?: string }>({ path: `/domains/${id}/discover`, method: 'POST' }),
    /** AI 生成领域关键词 (DeepSeek, 按名称+描述) */
    suggestKeywords: (name: string, description?: string, count = 10) => request<KeywordSuggestionResult>({
      path: '/domains/suggest-keywords',
      method: 'POST',
      data: { name, description: description || undefined, count }
    })
  },
  sources: {
    listByDomain: (domainId: number) => request<PageResult<ManagedSource>>({
      path: '/sources/',
      query: { domain_id: domainId, skip: 0, limit: 100 }
    }),
    update: (id: number, payload: SourceUpdatePayload) => request<ManagedSource>({
      path: `/sources/${id}`,
      method: 'PUT',
      data: payload
    })
  },
  content: {
    list: (params: { domainId?: number | null; skip?: number; limit?: number; minScore?: number; top20Only?: boolean }) => request<PageResult<Article>>({
      path: '/content/items',
      query: {
        domain_id: params.domainId,
        min_score: params.minScore ?? 0.5,
        is_top20: params.top20Only ? true : undefined,
        sort: 'time',
        skip: params.skip ?? 0,
        limit: params.limit ?? PAGE_SIZE
      }
    }),
    detail: (articleId: number) => request<Article>({ path: `/content/items/${articleId}` }),
    /** 按需正文翻译: 非中文正文 LLM 译全文, 服务端缓存; 中文返回 skipped="zh" */
    translateContent: (articleId: number) => request<{ content_zh: string | null; cached: boolean; skipped?: string }>({
      path: `/mp/article/${articleId}/translate`,
      method: 'POST'
    }),
    search: (query: string, domainId?: number | null, skip = 0) => request<PageResult<Article>>({
      path: '/content/search',
      query: { q: query, domain_id: domainId, skip, limit: PAGE_SIZE }
    })
  },
  articles: {
    top20: (domainId?: number | null, scoreDate?: string) => request<Top20Response>({
      path: domainId ? `/articles/top20/${domainId}` : '/articles/top20',
      query: { score_date: scoreDate }
    })
  },
  policy: {
    facets: () => request<PolicyFacets>({ path: '/policy/facets' }),
    list: (params: { region?: string; docType?: string; authority?: string; days?: number; query?: string; skip?: number }) => request<PageResult<Article>>({
      path: '/policy/documents',
      query: {
        region: params.region,
        doc_type: params.docType,
        authority: params.authority,
        days: params.days,
        q: params.query,
        sort: 'published_at',
        skip: params.skip ?? 0,
        limit: PAGE_SIZE
      }
    })
  },
  feedback: {
    submit: (articleId: number, relevanceScore: number, qualityScore: number, notes?: string) => request<FeedbackResult>({
      path: '/feedback/',
      method: 'POST',
      data: {
        article_id: articleId,
        relevance_score: relevanceScore,
        quality_score: qualityScore,
        notes: notes || undefined
      }
    })
  },
  interests: {
    recommendations: () => request<InterestRecommendations>({ path: '/interests/recommendations' }),
    /** 一键建域: 接受推荐建议或用户自填的领域信息, 创建后自动发现信源 */
    accept: (suggestion: InterestAcceptPayload) => request<{ success: boolean; domain_id: number; domain_name: string; message: string }>({
      path: '/interests/accept',
      method: 'POST',
      data: { ...suggestion, auto_discover: suggestion.auto_discover ?? true }
    }),
    trackArticle: (articleId: number) => request<{ success: boolean }>({
      path: '/interests/track',
      method: 'POST',
      data: { signal_type: 'article_click', article_id: articleId }
    }),
    trackSearch: (query: string) => request<{ success: boolean }>({
      path: '/interests/track',
      method: 'POST',
      data: { signal_type: 'search', detail: { query } }
    })
  }
}
