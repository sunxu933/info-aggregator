'use client'

import { Suspense, useEffect, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { PageTitle } from '@/components/page-title'
import { trackInterest } from '@/lib/track'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ArticleCard } from '@/components/article-card'
import apiClient from '@/lib/api'
import { Search as SearchIcon } from 'lucide-react'

const PAGE_SIZE = 20

function SearchInner() {
  const router = useRouter()
  const searchParams = useSearchParams()
  // URL 是查询的唯一事实源: q/domain/sort/skip 都在地址栏, 刷新/分享/后退不丢
  const q = searchParams.get('q') ?? ''
  const domainParam = searchParams.get('domain') ?? 'all'
  const sort = searchParams.get('sort') === 'time' ? 'time' : 'score'
  const skip = Math.max(0, parseInt(searchParams.get('skip') ?? '0', 10) || 0)

  const [input, setInput] = useState(q)
  // 输入框只反映"正在编辑"的内容; URL 变化 (后退/前进) 时同步回输入框
  useEffect(() => {
    setInput(q)
  }, [q])

  const { data: domains } = useQuery({
    queryKey: ['search-domains'],
    // status=active: 归档域不出现在领域下拉 (设置页保留全量)
    queryFn: () => apiClient.domains.list({ limit: 50, status: 'active' }),
  })

  const enabled = q.trim().length >= 2
  const { data, isLoading, isError, error, isFetching } = useQuery({
    queryKey: ['search-results', q, domainParam, sort, skip],
    queryFn: () =>
      apiClient.content.search({
        q: q.trim(),
        ...(domainParam !== 'all' ? { domain_id: Number(domainParam) } : {}),
        sort,
        skip,
        limit: PAGE_SIZE,
      }),
    enabled,
    placeholderData: (prev: any) => prev,
  })

  // "加载更多"是追加而非替换: 按页累积, q/领域/排序任一变化即清空重来
  const [acc, setAcc] = useState<any[]>([])
  useEffect(() => {
    setAcc([])
  }, [q, domainParam, sort])
  useEffect(() => {
    const pageItems: any[] = data?.items ?? []
    if (pageItems.length > 0) {
      setAcc((prev) => {
        const merged = skip === 0 ? pageItems : [...prev, ...pageItems]
        const seen = new Set<number>()
        return merged.filter((it: any) => {
          const id = it.id ?? it.article_id
          if (id == null) return true
          if (seen.has(id)) return false
          seen.add(id)
          return true
        })
      })
    } else if (skip === 0) {
      setAcc([])
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data])

  const total = data?.total ?? 0
  const items: any[] = acc
  const loaded = acc.length
  const hasMore = enabled && acc.length < total && (data?.items?.length ?? 0) > 0

  function navigate(next: { q?: string; domain?: string; sort?: string; skip?: number }) {
    const params = new URLSearchParams()
    const nq = next.q ?? q
    const nd = next.domain ?? domainParam
    const ns = next.sort ?? sort
    // 翻页以外的任何变化都回到第一页
    const nskip = next.skip ?? 0
    if (nq.trim()) params.set('q', nq.trim())
    if (nd !== 'all') params.set('domain', nd)
    if (ns !== 'score') params.set('sort', ns)
    if (nskip > 0) params.set('skip', String(nskip))
    router.replace(`/search${params.toString() ? `?${params.toString()}` : ''}`)
  }

  function submit() {
    if (input.trim().length >= 2) {
      // 无感埋点: 搜索关键词反映近期关注点
      trackInterest('search', { detail: { query: input.trim() }, dedupeKey: `search:${input.trim()}` })
      navigate({ q: input.trim(), skip: 0 })
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageTitle title="搜索" />
      <div className="text-center">
        <h1 className="text-2xl font-bold">搜索文章</h1>
        <p className="mt-1 text-sm text-muted-foreground">按标题、摘要与正文检索已采集内容</p>
      </div>

      <div className="flex flex-wrap gap-2">
        <Input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') submit()
          }}
          placeholder="输入关键词，至少 2 个字符"
          className="min-w-[200px] flex-1"
        />
        <Select
          value={domainParam}
          onValueChange={(v) => navigate({ domain: v })}
        >
          <SelectTrigger className="w-40"><SelectValue placeholder="全部领域" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部领域</SelectItem>
            {(domains?.items ?? []).map((d: any) => (
              <SelectItem key={d.id} value={String(d.id)}>{d.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={sort} onValueChange={(v) => navigate({ sort: v })}>
          <SelectTrigger className="w-32"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="score">按质量分</SelectItem>
            <SelectItem value="time">按时间</SelectItem>
          </SelectContent>
        </Select>
        <Button onClick={submit}>
          <SearchIcon className="mr-1 h-4 w-4" />
          搜索
        </Button>
      </div>

      {!enabled && (
        <p className="text-center text-sm text-muted-foreground">
          输入至少 2 个字符开始搜索
        </p>
      )}

      {enabled && isLoading && (
        <Card><CardContent className="py-12 text-center text-muted-foreground">搜索中...</CardContent></Card>
      )}

      {enabled && isError && (
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">搜索失败</p>
            <p className="text-sm text-red-500 mt-1">{error?.message}</p>
          </CardContent>
        </Card>
      )}

      {enabled && !isLoading && !isError && (
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            找到 {total} 条结果
            {isFetching && <span className="ml-2">更新中…</span>}
            {total > loaded && `（已显示 ${loaded} 条）`}
          </p>
          {items.length === 0 ? (
            <Card><CardContent className="py-12 text-center text-muted-foreground">未找到相关内容</CardContent></Card>
          ) : (
            <>
              {items.map((article: any) => (
                <ArticleCard
                  key={article.id ?? article.article_id}
                  article={article}
                  showDomain={domainParam === 'all'}
                  highlight={q}
                />
              ))}
              {hasMore && (
                <div className="flex justify-center pt-2">
                  <Button
                    variant="outline"
                    disabled={isFetching}
                    onClick={() => navigate({ skip: skip + items.length })}
                  >
                    {isFetching ? '加载中...' : '加载更多'}
                  </Button>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

export default function SearchPage() {
  // useSearchParams 需要 Suspense 边界 (Next 14 对静态预渲染页面的要求)
  return (
    <Suspense fallback={<div className="py-20 text-center text-muted-foreground">加载中...</div>}>
      <SearchInner />
    </Suspense>
  )
}
