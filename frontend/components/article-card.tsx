import { formatDistanceToNow } from 'date-fns'
import { zhCN } from 'date-fns/locale'
import { ExternalLink } from 'lucide-react'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { QualityBadge } from './quality-badge'
import { cn } from '@/lib/utils'

interface ArticleCardProps {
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
    /** 原文标题（有中文译文时同时给出，方便对照） */
    title_original?: string
    /** true 表示标题/摘要是中文译文 */
    translated?: boolean
    final_score?: number
    final_rank_score?: number
    depth_score?: number
    uniqueness_score?: number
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
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return null
  return formatDistanceToNow(d, { addSuffix: true, locale: zhCN })
}

export function ArticleCard({ article, showRank = false, actions }: ArticleCardProps) {
  const score = article.final_score ?? article.final_rank_score
  const summary = article.content_summary || article.excerpt
  const time = formatTime(article.published_at)
  // 源站没给发布日期时，后端回退成"收录时间"并打 estimated 标记 ——
  // 这时必须说清楚是收录时间，否则一篇 2024 年的旧文会显示成"今天"。
  const timeLabel = article.published_at_estimated
    ? time
      ? `收录于 ${time}`
      : null
    : time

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
            <a
              href={article.url}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-lg hover:text-primary transition-colors line-clamp-2"
            >
              {article.title}
            </a>

            {article.translated && article.title_original && (
              <div className="mt-1 text-xs text-muted-foreground line-clamp-1">
                原文: {article.title_original}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-3 mt-2 text-sm">
              {article.source_name && (
                <span className="text-muted-foreground">
                  来源: {article.source_name}
                </span>
              )}

              {timeLabel && (
                <span
                  className="text-muted-foreground"
                  title={
                    article.published_at_estimated
                      ? '源站未标注发布日期，此处为平台收录时间'
                      : undefined
                  }
                >
                  {timeLabel}
                </span>
              )}

              {score !== undefined && score !== null && (
                <QualityBadge score={score} />
              )}

              {article.is_top20 && (
                <Badge variant="secondary" className="text-xs">
                  Top20
                </Badge>
              )}
            </div>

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
                {summary}
              </p>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button asChild variant="outline" size="sm">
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
