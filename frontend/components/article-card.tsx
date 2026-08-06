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
    final_score?: number
    final_rank_score?: number
    depth_score?: number
    uniqueness_score?: number
    is_top20?: boolean
    daily_rank?: number
    content_summary?: string
    excerpt?: string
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

            <div className="flex flex-wrap items-center gap-3 mt-2 text-sm">
              {article.source_name && (
                <span className="text-muted-foreground">
                  来源: {article.source_name}
                </span>
              )}

              {time && <span className="text-muted-foreground">{time}</span>}

              {score !== undefined && score !== null && (
                <QualityBadge score={score} />
              )}

              {article.is_top20 && (
                <Badge variant="secondary" className="text-xs">
                  Top20
                </Badge>
              )}
            </div>

            {article.depth_score !== undefined && (
              <div className="flex gap-2 mt-2">
                <Badge variant="outline" className="text-xs">
                  深度: {article.depth_score.toFixed(2)}
                </Badge>
                {article.uniqueness_score !== undefined && (
                  <Badge variant="outline" className="text-xs">
                    独特性: {article.uniqueness_score.toFixed(2)}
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
