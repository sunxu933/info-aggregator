'use client'

import { useQuery } from '@tanstack/react-query'
import { ArticleCard } from './article-card'
import { Card, CardContent } from '@/components/ui/card'
import { RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import apiClient from '@/lib/api'

interface Top20ListProps {
  domainId: number
  date?: string
}

export function Top20List({ domainId, date }: Top20ListProps) {
  const { data: top20, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['top20', domainId, date],
    queryFn: () => apiClient.articles.getTop20(domainId, date),
    enabled: !!domainId
  })

  if (isLoading) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <div className="text-muted-foreground">加载中...</div>
        </CardContent>
      </Card>
    )
  }

  if (isError) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <p className="text-red-500 mb-2">加载失败</p>
          <p className="text-sm text-muted-foreground">{error?.message}</p>
          <Button variant="outline" size="sm" onClick={() => refetch()} className="mt-4">
            重试
          </Button>
        </CardContent>
      </Card>
    )
  }

  if (!top20?.items || top20.items.length === 0) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <p className="text-muted-foreground mb-2">暂无Top20文章</p>
          <p className="text-sm text-muted-foreground">
            等待文章采集和评分完成
          </p>
        </CardContent>
      </Card>
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button
          onClick={() => refetch()}
          variant="outline"
          size="sm"
          disabled={isFetching}
        >
          <RefreshCw className={`h-4 w-4 mr-2 ${isFetching ? 'animate-spin' : ''}`} />
          刷新
        </Button>
      </div>

      {top20.items.map((article: any, index: number) => (
        <ArticleCard
          key={article.article_id || article.id}
          article={{ ...article, daily_rank: index + 1 }}
          showRank={true}
        />
      ))}
    </div>
  )
}
