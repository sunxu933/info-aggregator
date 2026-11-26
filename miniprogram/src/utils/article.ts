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

/** 把 HTML 实体解码成可读字符 (标题/来源名/作者展示前都要过一遍)。 */
export function decodeEntities(value: string): string {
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

/** 按出现顺序抽取正文快照里的外链图片 (仅 http(s), 去重) */
export function extractImageUrls(content?: string | null): string[] {
  if (!content?.trim()) return []
  const urls: string[] = []
  const re = /<img\b[^>]*?src\s*=\s*(["'])([^"']+)\1[^>]*>/gi
  let match: RegExpExecArray | null
  while ((match = re.exec(content)) !== null) {
    if (/^https?:\/\//i.test(match[2]) && !urls.includes(match[2])) urls.push(match[2])
  }
  return urls
}

export type ContentBlock = { kind: 'text'; value: string } | { kind: 'img'; value: string }

const CAPTION_RE = /^(图片|照片|图像|配图|图片来源|图片说明|图[:：]|Image|Photo|Fig)/i

/**
 * 把原文快照里的图片回插到纯文本段落流中。
 *
 * 译文 (content_zh) 是纯文本 —— 翻译时剥掉了 HTML, <img> 会丢失; 原文的纯文本
 * 视图同样剥掉了 HTML。这里按「图片：…」说明段落作锚点把图插回说明上方
 * (原文里图总是紧挨说明文字), 剩余图片在段落间均匀铺开。
 */
export function mergeImagesIntoParagraphs(paragraphs: string[], images: string[]): ContentBlock[] {
  const blocks: ContentBlock[] = paragraphs.map((p) => ({ kind: 'text', value: p }))
  if (images.length === 0) return blocks

  let imgIdx = 0
  for (let i = 0; i < blocks.length && imgIdx < images.length; i++) {
    if (blocks[i].kind === 'text' && CAPTION_RE.test(blocks[i].value)) {
      blocks.splice(i, 0, { kind: 'img', value: images[imgIdx++] })
      i++
    }
  }
  const leftover = images.length - imgIdx
  if (leftover > 0) {
    const step = Math.max(1, Math.floor(blocks.length / (leftover + 1)))
    for (let k = leftover; k >= 1; k--) {
      const pos = Math.min(blocks.length, step * k)
      blocks.splice(pos, 0, { kind: 'img', value: images[imgIdx++] })
    }
  }
  return blocks
}

export function estimatedReadingMinutes(article: Article): number | null {
  if (typeof article.word_count === 'number' && article.word_count > 0) {
    return Math.max(1, Math.ceil(article.word_count / 400))
  }
  const length = article.content?.replace(/\s/g, '').length ?? 0
  return length > 0 ? Math.max(1, Math.ceil(length / 500)) : null
}

const CJK_RE = /[\u4e00-\u9fff]/

/**
 * 这篇是否是中文内容 —— 决定要不要调「翻译成中文」。
 *
 * 只看 language 列不可靠（它是入库时粗判的，可能为 null），
 * 所以服务端已经按正文比例做了终审；这里做的是**客户端预判**，
 * 用来决定"打开文章时要不要自动触发翻译"。中文文章不自动翻译：
 * 翻了既花钱，又会把原文替换成模型改写过的版本。
 */
export function isChineseArticle(article: Pick<Article, 'language' | 'title' | 'excerpt' | 'content'>): boolean {
  if (article.language === 'zh') return true
  if (article.language === 'en') return false
  const sample = `${article.title ?? ''} ${article.excerpt ?? ''}`
  if (!sample.trim()) return false
  const cjk = (sample.match(new RegExp(CJK_RE, 'g')) || []).length
  const letters = sample.replace(/[^0-9a-zA-Z\u4e00-\u9fff]/g, '').length
  return letters > 0 && cjk / letters >= 0.3
}
