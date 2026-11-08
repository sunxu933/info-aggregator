export function parseApiDate(value: string): Date {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return new Date(`${value}T00:00:00Z`)
  }
  if (/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)) {
    return new Date(value)
  }
  return new Date(`${value}Z`)
}

function pad(value: number): string {
  return String(value).padStart(2, '0')
}

export function toLocalDate(value = new Date()): string {
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`
}

export function formatAbsolute(value?: string | null): string | null {
  if (!value) return null
  const date = parseApiDate(value)
  if (Number.isNaN(date.getTime())) return null
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function formatRelative(value?: string | null, now = Date.now()): string | null {
  if (!value) return null
  const date = parseApiDate(value)
  const timestamp = date.getTime()
  if (Number.isNaN(timestamp)) return null
  const elapsed = Math.max(0, now - timestamp)
  const minutes = Math.floor(elapsed / 60000)
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days} 天前`
  return `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())}`
}

export function freshness(value?: string | null, now = Date.now()): 'fresh' | 'recent' | 'week' | 'old' {
  if (!value) return 'old'
  const timestamp = parseApiDate(value).getTime()
  if (!Number.isFinite(timestamp)) return 'old'
  const hours = Math.max(0, now - timestamp) / 3600000
  if (hours <= 24) return 'fresh'
  if (hours <= 72) return 'recent'
  if (hours <= 168) return 'week'
  return 'old'
}

export function articleTime(article: { published_at?: string | null; published_at_estimated?: boolean; fetched_at?: string | null }) {
  const value = article.published_at_estimated
    ? article.fetched_at || article.published_at
    : article.published_at || article.fetched_at
  return {
    value,
    label: article.published_at_estimated ? '收录' : '发布',
    relative: formatRelative(value),
    absolute: formatAbsolute(value),
    freshness: freshness(value)
  }
}
