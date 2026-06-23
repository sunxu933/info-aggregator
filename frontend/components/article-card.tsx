import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { QualityBadge } from './quality-badge'

interface ArticleCardProps {
  article: {
    id?: number
    title: string
    url: string
    source_name?: string
    published_at?: string
    final_score?: number
    depth_score?: number
    uniqueness_score?: number
    is_top20?: boolean
    daily_rank?: number
    content_summary?: string
  }
  showRank?: boolean
}

export function ArticleCard({ article, showRank = false }: ArticleCardProps) {
  return (
    <Card className="hover:shadow-md transition-shadow">
      <CardContent className="py-4">
        <div className="flex gap-4">
          {showRank && article.daily_rank && (
            <div className={`
              flex-shrink-0 w-10 h-10 rounded-full flex items-center justify-center text-lg font-bold
              ${article.daily_rank <= 3 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'}
            `}>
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

              {article.published_at && (
                <span className="text-muted-foreground">
                  {new Date(article.published_at).toLocaleString('zh-CN')}
                </span>
              )}

              {article.final_score !== undefined && (
                <QualityBadge score={article.final_score} />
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

            {article.content_summary && (
              <p className="mt-3 text-sm text-muted-foreground line-clamp-2">
                {article.content_summary}
              </p>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
