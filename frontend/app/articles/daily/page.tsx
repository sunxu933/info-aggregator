'use client'

import { useQuery } from '@tanstack/react-query'
import { useParams } from 'next/navigation'
import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { ArrowLeft, Calendar } from 'lucide-react'

export default function DailyTop20Page() {
  const params = useParams()
  const domainId = '1' // 默认使用PropTech领域
  const date = params.date || new Date().toISOString().split('T')[0]

  const { data: top20, isLoading } = useQuery({
    queryKey: ['top20', domainId, date],
    queryFn: async () => {
      const response = await fetch(
        `http://localhost:8000/api/v1/articles/top20/${domainId}?date=${date}`
      )
      if (!response.ok) throw new Error('Failed to fetch top20')
      return response.json()
    },
    enabled: !!domainId
  })

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link href="/domains/1">
            <Button variant="ghost" size="icon">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <h1 className="text-3xl font-bold">每日Top20文章</h1>
            <div className="flex items-center gap-2 text-muted-foreground">
              <Calendar className="h-4 w-4" />
              <span>{date}</span>
            </div>
          </div>
        </div>
        <Button onClick={() => window.location.reload()} variant="outline">
          刷新
        </Button>
      </div>

      {isLoading ? (
        <div className="flex items-center justify-center h-64">
          <div className="text-muted-foreground">加载中...</div>
        </div>
      ) : !top20?.items || top20.items.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-2">暂无Top20文章</p>
            <p className="text-sm text-muted-foreground">
              该日期可能还没有完成文章采集和评分
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {top20.items.map((article: any, index: number) => (
            <Card key={article.id} className="hover:shadow-md transition-shadow">
              <CardContent className="py-4">
                <div className="flex gap-4">
                  <div className="flex-shrink-0">
                    <div className={`
                      w-12 h-12 rounded-full flex items-center justify-center text-lg font-bold
                      ${index < 3 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'}
                    `}>
                      {index + 1}
                    </div>
                  </div>

                  <div className="flex-1 min-w-0">
                    <a
                      href={article.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-medium text-lg hover:text-primary transition-colors line-clamp-2"
                    >
                      {article.title}
                    </a>

                    <div className="flex flex-wrap items-center gap-4 mt-2 text-sm">
                      <span className="text-muted-foreground">
                        来源: {article.source_name || '未知'}
                      </span>

                      {article.published_at && (
                        <span className="text-muted-foreground">
                          {new Date(article.published_at).toLocaleString('zh-CN')}
                        </span>
                      )}

                      <Badge variant="secondary">
                        评分: {article.final_score?.toFixed(2)}
                      </Badge>

                      {article.depth_score && (
                        <Badge variant="outline">
                          深度: {article.depth_score.toFixed(2)}
                        </Badge>
                      )}

                      {article.uniqueness_score && (
                        <Badge variant="outline">
                          独特性: {article.uniqueness_score.toFixed(2)}
                        </Badge>
                      )}
                    </div>

                    {article.content_summary && (
                      <p className="mt-3 text-sm text-muted-foreground line-clamp-2">
                        {article.content_summary}
                      </p>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  )
}
