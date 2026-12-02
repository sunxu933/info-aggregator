import type { Domain, ManagedSource, TaskStats } from '../types/api'
import { parseApiDate } from '../utils/date'
import { api } from './api'

export interface WorkspaceSnapshot {
  domains: Domain[]
  sources: ManagedSource[]
  taskStats: TaskStats | null
}

export async function loadWorkspace(includeTasks = false): Promise<WorkspaceSnapshot> {
  const [domainPage, firstSourcePage, taskStats] = await Promise.all([
    api.domains.listAll(),
    api.sources.list(),
    includeTasks ? api.tasks.stats() : Promise.resolve(null)
  ])
  const domains = [...domainPage.items]
  while (domains.length < domainPage.total) {
    const page = await api.domains.listAll(domains.length)
    if (page.items.length === 0) break
    domains.push(...page.items)
  }
  const sources = [...firstSourcePage.items]
  while (sources.length < firstSourcePage.total) {
    const page = await api.sources.list(undefined, sources.length)
    if (page.items.length === 0) break
    sources.push(...page.items)
  }
  return { domains, sources, taskStats }
}

export function isSourceFailed(source: ManagedSource): boolean {
  return (source.consecutive_failures ?? 0) > 0 || ['error', 'failed'].includes(source.status)
}

export function latestSourceFetch(sources: ManagedSource[]): string | null {
  return sources.reduce<string | null>((latest, source) => {
    if (!source.last_fetch_at) return latest
    if (!latest) return source.last_fetch_at
    return parseApiDate(source.last_fetch_at).getTime() > parseApiDate(latest).getTime()
      ? source.last_fetch_at
      : latest
  }, null)
}
