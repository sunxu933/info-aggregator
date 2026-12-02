import Link from 'next/link'
import { useEffect, useState } from 'react'
import { formatDistanceToNow } from 'date-fns'
import { zhCN } from 'date-fns/locale'
import { ExternalLink } from 'lucide-react'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { QualityBadge } from './quality-badge'
import { cn } from '@/lib/utils'
import { trackInterest } from '@/lib/track'
import { isVisitedArticle, markArticleVisited } from '@/lib/visited'
import { parseApiDate } from '@/lib/time'

interface ArticleCardProps {
  /** "全部领域"视图下展示领域标签 (选定了领域时标签是冗余的) */
  showDomain?: boolean
  /** 搜索页传入查询词: 标题/摘要里的命中片段高亮 (纯文本切分, 不碰 innerHTML) */
  highlight?: string
  article: {
    id?: number
    article_id?: number
    title: string
    url: string
    source_name?: string
    published_at?: string
    /**
     * true 表示 published_at 其实是"收录时间"（源站没给发布日期），
     * 这时展示成"收录于…"而不是冒充发布时间。
     */
    published_at_estimated?: boolean
    /** 平台收录时间 — 与发布时间差值大说明是补收的旧文 */
    fetched_at?: string
    /** 原文标题（有中文译文时同时给出，方便对照） */
    title_original?: string
    /** true 表示标题/摘要是中文译文 */
    translated?: boolean
    final_score?: number
    final_rank_score?: number
    depth_score?: number
    uniqueness_score?: number
    /** LLM 精排的推荐理由 (可解释文本, 替代裸分数给用户讲"为什么推荐") */
    reasoning?: string | null
    /** 内容流/搜索/趋势接口里同一字段的名称 (Top20 接口叫 reasoning) */
    p2_reasoning?: string | null
    /** 域内百分位: 内容流/详情叫 final_rank_percentile, Top20 叫 percentile */
    final_rank_percentile?: number | null
    percentile?: number | null
    /** 所属领域 (内容流/搜索/趋势返回; "全部领域"视图下展示成可点标签) */
    domain_id?: number | null
    domain_name?: string | null
    is_top20?: boolean
    daily_rank?: number
    content_summary?: string
    excerpt?: string
    /** 政策文件的结构化字段（只有政策类文章会有值） */
    doc_issuing_authority?: string | null
    doc_region?: string | null
    doc_number?: string | null
    doc_type?: string | null
    doc_effective_date?: string | null
    has_policy_fields?: boolean
  }
  showRank?: boolean
  /** 额外操作区（如反馈按钮） */
  actions?: React.ReactNode
}

function formatTime(value?: string): string | null {
  if (!value) return null
  const d = parseApiDate(value)
  if (Number.isNaN(d.getTime())) return null
  return formatDistanceToNow(d, { addSuffix: true, locale: zhCN })
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * 按 (多个) 查询词高亮文本。split 带捕获组会把命中片段原样返回,
 * 与词表做不区分大小写的全等比对识别命中 —— 不用正则 test (gi 的
 * lastIndex 陷阱), 也不拼 HTML (XSS 面为零)。
 */
function HighlightText({
  text,
  query,
  className,
}: {
  text: string
  query?: string
  className?: string
}) {
  const terms = (query ?? '').trim().split(/\s+/).filter(Boolean)
  if (!terms.length || !text) {
    return <span className={className}>{text}</span>
  }
  const lowerTerms = terms.map((t) => t.toLowerCase())
  const re = new RegExp(`(${terms.map(escapeRegExp).join('|')})`, 'gi')
  const parts = text.split(re)
  return (
    <span className={className}>
      {parts.map((part, i) =>
        lowerTerms.includes(part.toLowerCase()) ? (
          <mark
            key={i}
            className="bg-yellow-200 text-inherit dark:bg-yellow-800/60"
          >
            {part}
          </mark>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </span>
  )
}

/** 绝对时间（hover 提示用），如 "2026/11/03 14:22"。 */
function formatAbsolute(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0')
  return (
    `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())}` +
    ` ${p(d.getHours())}:${p(d.getMinutes())}`
  )
}

/**
 * 新鲜度档位（按发布时间；源站没给日期时按收录时间）：
 * ≤24h 绿 / ≤3 天 蓝 / ≤7 天 黄 / 更久 灰 —— 一眼扫出"这条还新不新鲜"。
 */
function freshnessClasses(d: Date): string {
  const ageH = (Date.now() - d.getTime()) / 3600000
  if (!Number.isFinite(ageH)) return ''
  if (ageH <= 24) {
    return 'bg-green-100 text-green-800 dark:bg-green-950/60 dark:text-green-300'
  }
  if (ageH <= 72) {
    return 'bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300'
  }
  if (ageH <= 168) {
    return 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
  }
  return 'bg-muted text-muted-foreground'
}

export function ArticleCard({
  article,
  showRank = false,
  actions,
  showDomain = false,
  highlight,
}: ArticleCardProps) {
  const score = article.final_score ?? article.final_rank_score
  const summary = article.content_summary || article.excerpt
  // 推荐理由: Top20 接口字段叫 reasoning, 其余接口叫 p2_reasoning
  const reasoning = article.reasoning ?? article.p2_reasoning
  // 域内百分位: 内容流/详情叫 final_rank_percentile, Top20 叫 percentile
  const percentile = article.final_rank_percentile ?? article.percentile ?? null
  // 已读标记: 点开过的文章标题变灰, 帮用户扫出新内容
  const articleId = article.article_id ?? article.id
  const [visited, setVisited] = useState(false)

  useEffect(() => {
    if (articleId != null && isVisitedArticle(Number(articleId))) {
      setVisited(true)
    }
  }, [articleId])

  function handleClick() {
    if (articleId != null) {
      trackInterest('article_click', { articleId: Number(articleId) })
      markArticleVisited(Number(articleId))
      setVisited(true)
    }
  }

  // ---- 时间口径 ----
  // 发布时间（真实）优先；源站没给日期（estimated）时回退收录时间并如实
  // 标注"收录于"。收录与发布相差 >24h 时额外补一个次级"收录于"徽章，
  // 提示这是补收的旧文 —— 新鲜度要看发布时间，而不是收录时间。
  const pubDate = article.published_at ? parseApiDate(article.published_at) : null
  const pubValid = pubDate !== null && !Number.isNaN(pubDate.getTime())
  const isEstimated = article.published_at_estimated === true
  const fetchedDate = article.fetched_at ? parseApiDate(article.fetched_at) : null
  const fetchedValid =
    fetchedDate !== null && !Number.isNaN(fetchedDate.getTime())
  const primary = pubValid && !isEstimated ? pubDate : fetchedValid ? fetchedDate : null
  const rel = (d: Date) => formatDistanceToNow(d, { addSuffix: true, locale: zhCN })
  const collectedLate =
    pubValid &&
    !isEstimated &&
    fetchedValid &&
    fetchedDate!.getTime() - pubDate!.getTime() > 24 * 3600 * 1000

  return (
    <Card className="hover:shadow-md transition-shadow">
      <CardContent className="py-4">
        <div className="flex gap-4">
          {showRank && article.daily_rank && (
            <div
              className={cn(
                'flex-shrink-0 w-10 h-10 rounded-full flex items-center justify-center text-lg font-bold',
                article.daily_rank <= 3
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-muted text-muted-foreground',
              )}
            >
              {article.daily_rank}
            </div>
          )}

          <div className="flex-1 min-w-0">
            <Link
              href={`/articles/${article.article_id ?? article.id}`}
              className={cn(
                'font-medium text-lg hover:text-primary transition-colors line-clamp-2',
                visited && 'text-muted-foreground',
              )}
              onClick={handleClick}
            >
              {highlight ? (
                <HighlightText text={article.title} query={highlight} />
              ) : (
                article.title
              )}
            </Link>

            {article.translated && article.title_original && (
              <div className="mt-1 text-xs text-muted-foreground line-clamp-1">
                原文: {article.title_original}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-3 mt-2 text-sm">
              {showDomain && article.domain_id != null && article.domain_name && (
                <Link href={`/domains/${article.domain_id}`} className="group/domain">
                  <Badge
                    variant="outline"
                    className="text-xs text-muted-foreground group-hover/domain:border-primary group-hover/domain:text-primary"
                  >
                    {article.domain_name}
                  </Badge>
                </Link>
              )}
              {article.source_name && (
                <span className="text-muted-foreground">
                  来源: {article.source_name}
                </span>
              )}

              {primary && (
                <span
                  className={cn(
                    'inline-flex items-center rounded-md px-1.5 py-0.5 text-xs font-medium',
                    freshnessClasses(primary),
                  )}
                  title={
                    pubValid && !isEstimated
                      ? [
                          `发布: ${formatAbsolute(primary)}`,
                          fetchedValid ? `收录: ${formatAbsolute(fetchedDate!)}` : null,
                        ]
                          .filter(Boolean)
                          .join('\n')
                      : [
                          '源站未标注发布日期，此为平台收录时间',
                          fetchedValid ? `收录: ${formatAbsolute(fetchedDate!)}` : null,
                        ]
                          .filter(Boolean)
                          .join('\n')
                  }
                >
                  {pubValid && !isEstimated ? '发布 ' : '收录于 '}
                  {rel(primary)}
                </span>
              )}

              {collectedLate && fetchedDate && (
                <span
                  className="text-muted-foreground"
                  title={`收录: ${formatAbsolute(fetchedDate)}`}
                >
                  收录于 {formatTime(article.fetched_at)}
                </span>
              )}

              {score !== undefined && score !== null && !article.is_top20 && (
                <QualityBadge score={score} percentile={percentile} />
              )}

              {article.is_top20 && (
                <Badge variant="secondary" className="text-xs">
                  Top20
                </Badge>
              )}
            </div>

            {reasoning && (
              <div
                className="mt-2 w-full rounded-md bg-muted/60 px-2 py-1.5 text-xs text-muted-foreground"
                title="LLM 精排推荐理由"
              >
                💡 {reasoning}
              </div>
            )}
            {article.depth_score !== undefined && article.depth_score !== null && (
              <div className="flex gap-2 mt-2">
                <Badge variant="outline" className="text-xs">
                  深度: {article.depth_score.toFixed(2)}
                </Badge>
                {article.uniqueness_score !== undefined &&
                  article.uniqueness_score !== null && (
                  <Badge variant="outline" className="text-xs">
                    独特性: {article.uniqueness_score.toFixed(2)}
                  </Badge>
                )}
              </div>
            )}

            {article.has_policy_fields && (
              <div className="flex flex-wrap gap-2 mt-2">
                {article.doc_type && (
                  <Badge className="text-xs">{article.doc_type}</Badge>
                )}
                {article.doc_region && (
                  <Badge variant="outline" className="text-xs">
                    {article.doc_region}
                  </Badge>
                )}
                {article.doc_number && (
                  <Badge variant="outline" className="text-xs font-mono">
                    {article.doc_number}
                  </Badge>
                )}
                {article.doc_issuing_authority && (
                  <Badge variant="outline" className="text-xs">
                    {article.doc_issuing_authority}
                  </Badge>
                )}
                {article.doc_effective_date && (
                  <Badge variant="outline" className="text-xs">
                    {article.doc_effective_date} 起施行
                  </Badge>
                )}
              </div>
            )}

            {summary && (
              <p className="mt-3 text-sm text-muted-foreground line-clamp-2">
                {highlight ? (
                  <HighlightText text={summary} query={highlight} />
                ) : (
                  summary
                )}
              </p>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button
                asChild
                variant="outline"
                size="sm"
                onClick={handleClick}
              >
                <a href={article.url} target="_blank" rel="noopener noreferrer">
                  阅读原文
                  <ExternalLink className="ml-1 h-3.5 w-3.5" />
                </a>
              </Button>
              {actions}
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
