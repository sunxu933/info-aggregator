'use client'

import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ArticleCard } from './article-card'
import { RefreshCw, Star, ChevronLeft, ChevronRight, FileText } from 'lucide-react'
import apiClient from '@/lib/api'

interface ArticleListProps {
  domainId: number
}

const PAGE_SIZE_OPTIONS = [10, 20, 50, 100]

export function ArticleList({ domainId }: ArticleListProps) {
  const [isTop20Only, setIsTop20Only] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)

  // Build query params; only include is_top20 when toggled on
  const queryParams: Record<string, any> = {
    domain_id: domainId,
    skip: (page - 1) * pageSize,
    limit: pageSize,
  }
  if (isTop20Only) {
    queryParams.is_top20 = true
  }

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['articles', domainId, page, pageSize, isTop20Only],
    queryFn: () => apiClient.articles.list(queryParams),
    enabled: !!domainId,
    placeholderData: (prev: any) => prev,
  })

  const items = data?.items ?? []
  const total = data?.total ?? 0
  const totalPages = data?.pages ?? 1

  // Reset to page 1 when toggling Top20 filter (results may shrink)
  function toggleTop20() {
    setIsTop20Only((v) => !v)
    setPage(1)
  }

  // Reset to page 1 when changing page size
  function changePageSize(size: number) {
    setPageSize(size)
    setPage(1)
  }

  // ---- States ----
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
          <p className="text-red-500 mb-2">加载文章失败</p>
          <p className="text-sm text-muted-foreground">{error?.message}</p>
          <Button variant="outline" size="sm" onClick={() => refetch()} className="mt-4">
            重试
          </Button>
        </CardContent>
      </Card>
    )
  }

  return (
    <div className="space-y-4">
      {/* Filter bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          共 <span className="font-semibold text-foreground">{total}</span> 篇文章
          {isTop20Only && <span className="ml-1 text-xs">(Top20 筛选中)</span>}
        </p>
        <div className="flex items-center gap-2">
          <Button
            variant={isTop20Only ? 'default' : 'outline'}
            size="sm"
            onClick={toggleTop20}
            disabled={isFetching}
          >
            <Star className="h-3 w-3 mr-1" />
            {isTop20Only ? '只看 Top20' : '全部文章'}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            <RefreshCw className={`h-3 w-3 mr-1 ${isFetching ? 'animate-spin' : ''}`} />
            刷新
          </Button>
        </div>
      </div>

      {/* Empty state */}
      {items.length === 0 && (
        <Card>
          <CardContent className="py-12 text-center">
            <FileText className="h-10 w-10 mx-auto text-muted-foreground mb-3" />
            <p className="text-muted-foreground mb-1">
              {isTop20Only ? '暂无 Top20 文章' : '该领域还没有文章'}
            </p>
            <p className="text-sm text-muted-foreground">
              {isTop20Only
                ? '等待文章采集和评分完成'
                : '等待信源采集并入库后，这里会显示文章列表'}
            </p>
          </CardContent>
        </Card>
      )}

      {/* Article list */}
      {items.length > 0 && (
        <div className="space-y-3">
          {items.map((article: any) => {
            // Map ArticleResponse -> ArticleCard props
            // ArticleResponse has final_rank_score, is_top20, excerpt, source_name
            // ArticleCard expects: final_score, content_summary, is_top20
            const finalScore =
              article.final_rank_score ??
              article.stage2_final_score ??
              article.stage1_final_score
            return (
              <ArticleCard
                key={article.id}
                article={{
                  id: article.id,
                  title: article.title,
                  url: article.url,
                  source_name: article.source_name,
                  published_at: article.published_at,
                  final_score: finalScore,
                  depth_score: article.stage2_final_score,
                  uniqueness_score: article.stage1_final_score,
                  is_top20: article.is_top20,
                  content_summary: article.excerpt,
                }}
              />
            )
          })}
        </div>
      )}

      {/* Pagination footer */}
      {items.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <span>每页</span>
            <Select
              value={String(pageSize)}
              onValueChange={(v) => changePageSize(parseInt(v))}
            >
              <SelectTrigger className="h-8 w-[80px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {PAGE_SIZE_OPTIONS.map((n) => (
                  <SelectItem key={n} value={String(n)}>
                    {n}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <span>条</span>
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1 || isFetching}
            >
              <ChevronLeft className="h-4 w-4 mr-1" />
              上一页
            </Button>
            <span className="text-sm text-muted-foreground px-2">
              第 <span className="font-semibold text-foreground">{page}</span> / {totalPages} 页
            </span>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages || isFetching}
            >
              下一页
              <ChevronRight className="h-4 w-4 ml-1" />
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
