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

export interface PageResult<T> {
  items: T[]
  total: number
  skip?: number
  limit?: number
  page?: number
  page_size?: number
  pages?: number
}

export interface InterestAcceptPayload {
  name: string
  description?: string
  keywords?: Record<string, number>
  auto_discover?: boolean
}

export interface DomainUpdatePayload {
  name?: string
  description?: string
  keywords?: Record<string, number>
  status?: string
}

export interface ManagedSource {
  id: number
  domain_id: number
  name: string
  url: string
  rss_url?: string | null
  source_type?: string | null
  is_active: boolean
  status: string
  fetch_interval_minutes?: number | null
  authority_score?: number | null
  consecutive_failures?: number
  last_fetch_at?: string | null
}

export interface SourceCreatePayload {
  domain_id: number
  name: string
  url: string
  rss_url?: string
}

export interface SourceUpdatePayload {
  name?: string
  url?: string
  rss_url?: string | null
  is_active?: boolean
  status?: string
  fetch_interval_minutes?: number | null
}

export interface TaskItem {
  id: number
  task_type: string
  domain_id: number | null
  source_id: number | null
  status: string
  created_at: string
  updated_at: string
  started_at: string | null
  completed_at: string | null
  result: Record<string, unknown> | null
  error_message: string | null
}

export interface TaskStats {
  total_tasks: number
  pending_tasks: number
  running_tasks: number
  completed_tasks: number
  failed_tasks: number
  avg_duration_seconds: number | null
}

export interface TaskTriggerResult {
  task_id: string
  task_type: string
  status: string
  message: string
  estimated_time_seconds: number | null
}

export interface KeywordSuggestionResult {
  keywords: Record<string, number>
  count: number
  provider: string
  model: string
}
