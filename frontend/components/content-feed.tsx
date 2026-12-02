'use client'

import { useMemo, useState } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { RefreshCw, Star } from 'lucide-react'
import { ArticleCard } from './article-card'
import apiClient from '@/lib/api'

interface ContentFeedProps {
  domainId?: number | null
  minScore?: number | undefined
  pageSize?: number
  showTop20Toggle?: boolean
  resetKey?: string
}

export function ContentFeed({
  domainId = null,
  minScore,
  pageSize = 20,
  showTop20Toggle = true,
  resetKey,
}: ContentFeedProps) {
  const [isTop20Only, setIsTop20Only] = useState(false)
  const {
    data,
    isLoading,
    isError,
    error,
    refetch,
    isFetching,
    fetchNextPage,
    isFetchingNextPage,
  } = useInfiniteQuery({
    queryKey: ['content-feed', domainId, isTop20Only, minScore, pageSize, resetKey],
    queryFn: ({ pageParam }) =>
      apiClient.content.getItems({
        ...(domainId ? { domain_id: domainId } : {}),
        min_score: minScore,
        ...(isTop20Only ? { is_top20: true } : {}),
        sort: 'time',
        skip: pageParam * pageSize,
        limit: pageSize,
      }),
    initialPageParam: 0,
    getNextPageParam: (lastPage, allPages) => {
      const loaded = allPages.reduce((sum, page) => sum + page.items.length, 0)
      return lastPage.items.length > 0 && loaded < lastPage.total
        ? allPages.length
        : undefined
    },
  })

  const items = useMemo(() => {
    const seen = new Set<number>()
    return (data?.pages ?? []).flatMap((page) => page.items).filter((article: any) => {
      const id = article.id ?? article.article_id
      if (id == null || seen.has(id)) return false
      seen.add(id)
      return true
    })
  }, [data])

  const total = data?.pages[0]?.total ?? 0
  const lastPage = data?.pages.at(-1)
  const hasMore = items.length < total && (lastPage?.items.length ?? 0) > 0

  if (isLoading && items.length === 0) {
    return (
      <Card>
        <CardContent className="py-12 text-center text-muted-foreground">
          加载中...
        </CardContent>
      </Card>
    )
  }

  if (isError && items.length === 0) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <p className="text-red-500 mb-2">加载内容失败</p>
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
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          共 <span className="font-semibold text-foreground">{total}</span> 篇
          {isTop20Only && '（仅 Top20）'}
        </p>
        <div className="flex items-center gap-2">
          {showTop20Toggle && (
            <Button
              variant={isTop20Only ? 'default' : 'outline'}
              size="sm"
              onClick={() => setIsTop20Only((value) => !value)}
            >
              <Star className="mr-1 h-3.5 w-3.5" />
              仅看Top20
            </Button>
          )}
          <Button variant="outline" size="sm" onClick={() => refetch()} disabled={isFetching}>
            <RefreshCw className={`mr-1 h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
            刷新
          </Button>
        </div>
      </div>

      {items.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-2">暂无进入精选的文章</p>
            <p className="text-sm text-muted-foreground">
              内容流只展示当前 Top20，或在所属领域里排到前 20% 的文章
            </p>
          </CardContent>
        </Card>
      ) : (
        <>
          {items.map((article: any) => (
            <ArticleCard
              key={article.id ?? article.article_id}
              article={article}
              showDomain={domainId == null}
            />
          ))}
          {hasMore && (
            <div className="flex justify-center pt-2">
              <Button
                variant="outline"
                onClick={() => fetchNextPage()}
                disabled={isFetchingNextPage}
              >
                {isFetchingNextPage ? '加载中...' : '加载更多'}
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  )
}
