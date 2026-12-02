import type {
  Domain,
  DomainUpdatePayload,
  InterestAcceptPayload,
  KeywordSuggestionResult,
  ManagedSource,
  PageResult,
  SourceCreatePayload,
  SourceUpdatePayload,
  TaskItem,
  TaskStats,
  TaskTriggerResult
} from '../types/api'
import { request } from './request'

export const api = {
  domains: {
    listAll: (skip = 0) => request<PageResult<Domain>>({
      path: '/domains/',
      query: { skip, limit: 100 }
    }),
    get: (id: number) => request<Domain>({ path: `/domains/${id}` }),
    update: (id: number, payload: DomainUpdatePayload) => request<Domain>({
      path: `/domains/${id}`,
      method: 'PUT',
      data: payload
    }),
    remove: (id: number) => request<void>({ path: `/domains/${id}`, method: 'DELETE' }),
    discover: (id: number) => request<{ task_id?: string }>({ path: `/domains/${id}/discover`, method: 'POST' }),
    suggestKeywords: (name: string, description?: string, count = 10) => request<KeywordSuggestionResult>({
      path: '/domains/suggest-keywords',
      method: 'POST',
      data: { name, description: description || undefined, count }
    })
  },
  sources: {
    list: (domainId?: number, skip = 0) => request<PageResult<ManagedSource>>({
      path: '/sources/',
      query: { domain_id: domainId, skip, limit: 100 }
    }),
    listByDomain: (domainId: number) => request<PageResult<ManagedSource>>({
      path: '/sources/',
      query: { domain_id: domainId, skip: 0, limit: 100 }
    }),
    create: (payload: SourceCreatePayload) => request<ManagedSource>({
      path: '/sources/', method: 'POST', data: payload
    }),
    update: (id: number, payload: SourceUpdatePayload) => request<ManagedSource>({
      path: `/sources/${id}`,
      method: 'PUT',
      data: payload
    })
  },
  tasks: {
    stats: () => request<TaskStats>({ path: '/tasks/stats' }),
    list: () => request<PageResult<TaskItem>>({
      path: '/tasks/', query: { skip: 0, limit: 50 }
    }),
    triggerFetch: (domainId: number) => request<TaskTriggerResult>({
      path: '/tasks/trigger/fetch', method: 'POST', query: { domain_id: domainId }
    })
  },
  interests: {
    accept: (suggestion: InterestAcceptPayload) => request<{ success: boolean; domain_id: number; domain_name: string; message: string }>({
      path: '/interests/accept',
      method: 'POST',
      data: { ...suggestion, auto_discover: suggestion.auto_discover ?? true }
    })
  }
}
