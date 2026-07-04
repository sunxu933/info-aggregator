'use client'

import { useQuery } from '@tanstack/react-query'
import { ArticleCard } from './article-card'
import { Card, CardContent } from '@/components/ui/card'
import { RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { FeedbackForm } from './feedback-form'
import { useToast } from '@/components/ui/use-toast'
import apiClient from '@/lib/api'

interface Top20ListProps {
  domainId: number
  date?: string
}

export function Top20List({ domainId, date }: Top20ListProps) {
  const { toast } = useToast()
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
        <div key={article.article_id || article.id} className="space-y-2">
          <ArticleCard
            article={{ ...article, daily_rank: index + 1 }}
            showRank={true}
          />
          <div className="pl-14">
            <FeedbackForm
              articleId={article.article_id || article.id}
              onSubmit={async (feedback) => {
                const id = article.article_id || article.id
                try {
                  await apiClient.feedback.submit({
                    article_id: id,
                    relevance_score: feedback.relevance_score,
                    quality_score: feedback.relevance_score,
                    notes: feedback.notes,
                  })
                  toast({ title: '反馈已提交', description: '感谢您的评分！' })
                } catch (err: any) {
                  toast({ title: '提交失败', description: err?.message || '请稍后重试', variant: 'destructive' })
                  throw err // 让 FeedbackForm 内部 catch 也捕获到
                }
              }}
            />
          </div>
        </div>
      ))}
    </div>
  )
}
