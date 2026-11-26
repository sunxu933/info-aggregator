export interface User {
  id: string
  username: string
  email: string | null
  role: string
  created_at: string
  updated_at: string
}

export interface AuthResponse {
  access_token: string
  token_type: 'bearer'
  user: User
}

export interface Domain {
  id: number
  name: string
  description?: string | null
  keywords: Record<string, number>
  status: 'active' | 'paused' | 'archived'
}

export interface Article {
  id: number
  article_id?: number
  title: string
  title_original?: string | null
  translated?: boolean
  content_zh?: string | null
  url: string
  excerpt?: string | null
  content_summary?: string | null
  content?: string | null
  author?: string | null
  source_name?: string | null
  source_id?: number
  source?: { id: number; name: string; url: string } | null
  domain_id?: number | null
  domain_name?: string | null
  domain?: { id: number; name: string } | null
  language?: string | null
  published_at?: string | null
  published_at_estimated?: boolean
  fetched_at?: string | null
  final_rank_score?: number | null
  final_score?: number | null
  final_rank_percentile?: number | null
  final_rank_confidence?: number | null
  p1_relevance_score?: number | null
  p1_timeliness_score?: number | null
  p1_importance_score?: number | null
  p2_citation_score?: number | null
  p2_cross_link_score?: number | null
  p2_depth_score?: number | null
  p2_uniqueness_score?: number | null
  /** LLM 精排的推荐理由 (可解释文本) */
  p2_reasoning?: string | null
  depth_score?: number | null
  uniqueness_score?: number | null
  is_top20?: boolean
  daily_rank?: number | null
  rank?: number
  percentile?: number
  word_count?: number | null
  doc_issuing_authority?: string | null
  doc_region?: string | null
  doc_number?: string | null
  doc_type?: string | null
  doc_effective_date?: string | null
  has_policy_fields?: boolean
  favorited_at?: string | null
}

export interface PageResult<T> {
  items: T[]
  total: number
  skip?: number
  limit?: number
  page?: number
  page_size?: number
  pages?: number
}

export interface Top20Response {
  domain_id: number | null
  domain_name: string
  score_date: string
  items: Article[]
  total_articles: number
  generated_at: string
}

export interface PolicyFacets {
  regions: string[]
  doc_types: string[]
  authorities: string[]
  domains: Array<{ id: number; name: string }>
}

export interface InterestSuggestion {
  name: string
  description: string
  keywords: Record<string, number>
  rationale: string
}

/** 一键建域载荷: 推荐建议或用户自填均可 */
export interface InterestAcceptPayload {
  name: string
  description?: string
  keywords?: Record<string, number>
  auto_discover?: boolean
}

export interface InterestRecommendations {
  success: boolean
  suggestions: InterestSuggestion[]
  reason?: string | null
  signal_count: number
}

export interface FeedbackResult {
  id: number
  article_id: number
  relevance_score: number
  quality_score: number
  hidden_from_top20: boolean
}

/** 领域管理: 可更新字段 */
export interface DomainUpdatePayload {
  name?: string
  description?: string
  keywords?: Record<string, number>
  status?: string
}

/** 领域管理: 信源条目 (列表轻量字段) */
export interface ManagedSource {
  id: number
  name: string
  url: string
  rss_url?: string | null
  source_type?: string | null
  is_active: boolean
  status: string
  fetch_interval_minutes?: number | null
  authority_score?: number | null
  last_fetch_at?: string | null
}

export interface SourceUpdatePayload {
  name?: string
  url?: string
  rss_url?: string | null
  is_active?: boolean
  status?: string
  fetch_interval_minutes?: number | null
}

/** AI 关键词建议响应 */
export interface KeywordSuggestionResult {
  keywords: Record<string, number>
  count: number
  provider: string
  model: string
}
