import type { Article } from '../types/api'

export function getArticleId(article: Article): number {
  return article.article_id ?? article.id
}

export function getArticleScore(article: Article): number | null {
  const value = article.final_score ?? article.final_rank_score
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

export function getArticleRank(article: Article): number | null {
  return article.rank ?? article.daily_rank ?? null
}

export function getArticleSummary(article: Article): string | null {
  const value = article.content_summary || article.excerpt
  return value?.trim() || null
}

function decodeEntities(value: string): string {
  const entities: Record<string, string> = {
    '&nbsp;': ' ',
    '&amp;': '&',
    '&lt;': '<',
    '&gt;': '>',
    '&quot;': '"',
    '&#39;': "'",
    '&apos;': "'"
  }
  return value
    .replace(/&(nbsp|amp|lt|gt|quot|apos);|&#39;/gi, (match) => entities[match.toLowerCase()] ?? match)
    .replace(/&#(\d+);/g, (_, code: string) => String.fromCodePoint(Number(code)))
    .replace(/&#x([0-9a-f]+);/gi, (_, code: string) => String.fromCodePoint(parseInt(code, 16)))
}

/** Convert untrusted article HTML to readable plain paragraphs instead of injecting it. */
export function articleParagraphs(content?: string | null): string[] {
  if (!content?.trim()) return []
  const withBreaks = content
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/<(script|style|noscript|iframe|object|embed)[^>]*>[\s\S]*?<\/\1>/gi, '')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|div|section|article|h[1-6]|li|blockquote|tr|figure)>/gi, '\n')
    .replace(/<li[^>]*>/gi, '• ')
  const text = decodeEntities(withBreaks.replace(/<[^>]+>/g, ''))
  return text
    .split(/\r?\n/)
    .map((paragraph) => paragraph.replace(/[\t \u00a0]+/g, ' ').trim())
    .filter(Boolean)
}

export function estimatedReadingMinutes(article: Article): number | null {
  if (typeof article.word_count === 'number' && article.word_count > 0) {
    return Math.max(1, Math.ceil(article.word_count / 400))
  }
  const length = article.content?.replace(/\s/g, '').length ?? 0
  return length > 0 ? Math.max(1, Math.ceil(length / 500)) : null
}
