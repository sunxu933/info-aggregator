'use client'

import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ArticleCard } from './article-card'
import { Card, CardContent } from '@/components/ui/card'
import { RefreshCw, MessageSquarePlus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { FeedbackForm } from './feedback-form'
import { useToast } from '@/components/ui/use-toast'
import apiClient, { apiErrorMessage } from '@/lib/api'
import { todayLocal } from '@/lib/time'
import { useAuth } from '@/lib/auth-context'

interface Top20ListProps {
  /** null = 全部领域（走全局 /articles/top20） */
  domainId: number | null
  date?: string
}

export function Top20List({ domainId, date }: Top20ListProps) {
  const { toast } = useToast()
  const queryClient = useQueryClient()
  const scoreDate = date ?? todayLocal()
  const { data: top20, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['top20', domainId, scoreDate],
    queryFn: () => apiClient.articles.getTop20(domainId ?? undefined, scoreDate),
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
      {top20.window_days > 0 && (
        <p className="text-sm text-muted-foreground">
          这一天没有单独快照，列表包含评分日在该日及之前 {top20.window_days} 天内入选的文章。
        </p>
      )}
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
        <Top20Item
          key={article.article_id || article.id}
          article={article}
          index={index}
          domainId={domainId}
          date={scoreDate}
          queryClient={queryClient}
          toast={toast}
        />
      ))}
    </div>
  )
}

function Top20Item({
  article,
  index,
  domainId,
  date,
  queryClient,
  toast,
}: {
  article: any
  index: number
  domainId: number | null
  date?: string
  queryClient: QueryClient
  toast: (opts: any) => void
}) {
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const readOnly = useAuth().user?.role === 'demo'

  return (
    <div className="space-y-2">
      <ArticleCard
        article={{ ...article, daily_rank: index + 1 }}
        showRank={true}
        actions={
          readOnly ? undefined : (
            <Button variant="ghost" size="sm" onClick={() => setFeedbackOpen((v) => !v)}>
              <MessageSquarePlus className="mr-1 h-3.5 w-3.5" />
              反馈
            </Button>
          )
        }
      />
      {feedbackOpen && (
        <div className="pl-14">
          <FeedbackForm
            articleId={article.article_id || article.id}
            onSubmit={async (feedback) => {
              const id = article.article_id || article.id
              try {
                const res = await apiClient.feedback.submit({
                  article_id: id,
                  relevance_score: feedback.relevance_score,
                  quality_score: feedback.quality_score,
                  notes: feedback.notes,
                })
                toast({ title: '反馈已提交', description: '感谢您的评分！' })

                // 负反馈:后端已隐藏该文章 → 失效 Top20 查询触发重排(原 #21 补位)
                if (res.hidden_from_top20) {
                  await queryClient.invalidateQueries({
                    queryKey: ['top20', domainId, date],
                  })
                }
              } catch (err: any) {
                toast({
                  title: '提交失败',
                  description: apiErrorMessage(err),
                  variant: 'destructive',
                })
                throw err
              }
            }}
          />
        </div>
      )}
    </div>
  )
}
