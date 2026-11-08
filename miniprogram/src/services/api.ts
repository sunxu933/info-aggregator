import type {
  Article,
  Domain,
  FeedbackResult,
  InterestRecommendations,
  InterestSuggestion,
  PageResult,
  PolicyFacets,
  Top20Response
} from '../types/api'
import { PAGE_SIZE } from './config'
import { request } from './request'

export const api = {
  domains: {
    list: () => request<PageResult<Domain>>({
      path: '/domains/',
      query: { status: 'active', skip: 0, limit: 100 }
    })
  },
  content: {
    list: (params: { domainId?: number | null; skip?: number; limit?: number; minScore?: number; top20Only?: boolean }) => request<PageResult<Article>>({
      path: '/content/items',
      query: {
        domain_id: params.domainId,
        min_score: params.minScore ?? 0.5,
        is_top20: params.top20Only ? true : undefined,
        skip: params.skip ?? 0,
        limit: params.limit ?? PAGE_SIZE
      }
    }),
    detail: (articleId: number) => request<Article>({ path: `/content/items/${articleId}` }),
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
  favorites: {
    list: (skip = 0) => request<PageResult<Article>>({
      path: '/me/favorites',
      query: { skip, limit: PAGE_SIZE }
    }),
    status: (articleId: number) => request<{ article_id: number; favorited: boolean; favorited_at?: string | null }>({
      path: `/me/favorites/${articleId}`
    }),
    add: (articleId: number) => request<{ article_id: number; favorited: true; favorited_at: string }>({
      path: `/me/favorites/${articleId}`,
      method: 'PUT'
    }),
    remove: (articleId: number) => request<{ article_id: number; favorited: false }>({
      path: `/me/favorites/${articleId}`,
      method: 'DELETE'
    })
  },
  interests: {
    recommendations: () => request<InterestRecommendations>({ path: '/interests/recommendations' }),
    accept: (suggestion: InterestSuggestion) => request<{ success: boolean; domain_id: number; message: string }>({
      path: '/interests/accept',
      method: 'POST',
      data: { ...suggestion, auto_discover: true }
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
