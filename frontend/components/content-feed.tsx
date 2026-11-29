'use client'

import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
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
  /** 外部重置信号（如切换领域时重置分页） */
  resetKey?: string
}

/**
 * 内容流列表：基于 /content/items，支持领域过滤、仅 Top20 开关与加载更多。
 * 兼容 /content/items 与 /content/feed 的 items 数据结构。
 */
export function ContentFeed({
  domainId = null,
  minScore,
  pageSize = 20,
  showTop20Toggle = true,
  resetKey,
}: ContentFeedProps) {
  const [page, setPage] = useState(1)
  const [isTop20Only, setIsTop20Only] = useState(false)
  const [items, setItems] = useState<any[]>([])

  useEffect(() => {
    setPage(1)
    setItems([])
  }, [domainId, isTop20Only, resetKey])

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['content-feed', domainId, page, isTop20Only, minScore, pageSize],
    queryFn: () =>
      apiClient.content.getItems({
        ...(domainId ? { domain_id: domainId } : {}),
        min_score: minScore,
        ...(isTop20Only ? { is_top20: true } : {}),
        // 最新资讯优先: 按发布时间倒排 (质量分仍作入场门槛)
        sort: 'time',
        skip: (page - 1) * pageSize,
        limit: pageSize,
      }),
    // react-query v5 签名：(previousData, previousQuery) => ...
    // 仅当上一条查询与当前查询同属一个领域（queryKey[1] 是 domainId）时
    // 才复用旧数据作占位（翻页时的 keepPrevious 行为不变）；
    // 切换领域时返回 undefined，避免旧领域的文章在新领域下短暂闪现
    placeholderData: (prev: any, prevQuery: any) =>
      prevQuery?.queryKey?.[1] === domainId ? prev : undefined,
  })

  useEffect(() => {
    if (data?.items?.length) {
      setItems((prev) => {
        const merged = page === 1 ? data.items : [...prev, ...data.items]
        const seen = new Set<number>()
        return merged.filter((it: any) => {
          const id = it.id ?? it.article_id
          if (id == null) return true
          if (seen.has(id)) return false
          seen.add(id)
          return true
        })
      })
    } else if (page === 1) {
      setItems([])
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data])

  const total = data?.total ?? 0
  const loaded = items.length
  const hasMore = loaded < total

  if (isLoading && page === 1 && items.length === 0) {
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
              onClick={() => setIsTop20Only((v) => !v)}
            >
              <Star className="mr-1 h-3.5 w-3.5" />
              仅看Top20
            </Button>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            <RefreshCw className={`mr-1 h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`} />
            刷新
          </Button>
        </div>
      </div>

      {items.length === 0 ? (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-2">暂无内容</p>
            <p className="text-sm text-muted-foreground">等待文章采集和评分完成</p>
          </CardContent>
        </Card>
      ) : (
        <>
          {items.map((article: any) => (
            <ArticleCard
              key={article.id ?? article.article_id}
              article={article}
              // "全部领域"视图下展示领域标签; 已选定领域时标签是冗余的
              showDomain={domainId == null}
            />
          ))}
          {hasMore && (
            <div className="flex justify-center pt-2">
              <Button
                variant="outline"
                onClick={() => setPage((p) => p + 1)}
                disabled={isFetching}
              >
                {isFetching ? '加载中...' : '加载更多'}
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  )
}
