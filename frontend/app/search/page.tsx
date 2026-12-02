'use client'

import { Suspense, useMemo, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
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
  const q = searchParams.get('q') ?? ''
  const domainParam = searchParams.get('domain') ?? 'all'
  const sort = searchParams.get('sort') === 'time' ? 'time' : 'score'
  const [input, setInput] = useState(q)
  const [lastQuery, setLastQuery] = useState(q)
  if (lastQuery !== q) {
    setLastQuery(q)
    setInput(q)
  }

  const { data: domains } = useQuery({
    queryKey: ['search-domains'],
    queryFn: () => apiClient.domains.list({ limit: 100, status: 'active' }),
  })

  const enabled = q.trim().length >= 2
  const {
    data,
    isLoading,
    isError,
    error,
    isFetching,
    fetchNextPage,
    isFetchingNextPage,
  } = useInfiniteQuery({
    queryKey: ['search-results', q, domainParam, sort],
    queryFn: ({ pageParam }) =>
      apiClient.content.search({
        q: q.trim(),
        ...(domainParam !== 'all' ? { domain_id: Number(domainParam) } : {}),
        sort,
        curated: true,
        skip: pageParam,
        limit: PAGE_SIZE,
      }),
    initialPageParam: 0,
    enabled,
    getNextPageParam: (lastPage, allPages) => {
      const loaded = allPages.reduce((sum, page) => sum + page.items.length, 0)
      return lastPage.items.length > 0 && loaded < lastPage.total ? loaded : undefined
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
  const hasMore = enabled && items.length < total && (lastPage?.items.length ?? 0) > 0

  function navigate(next: { q?: string; domain?: string; sort?: string; skip?: number }) {
    const params = new URLSearchParams()
    const nextQuery = next.q ?? q
    const nextDomain = next.domain ?? domainParam
    const nextSort = next.sort ?? sort
    const nextSkip = next.skip ?? 0
    if (nextQuery.trim()) params.set('q', nextQuery.trim())
    if (nextDomain !== 'all') params.set('domain', nextDomain)
    if (nextSort !== 'score') params.set('sort', nextSort)
    if (nextSkip > 0) params.set('skip', String(nextSkip))
    router.replace(`/search${params.toString() ? `?${params.toString()}` : ''}`)
  }

  function submit() {
    if (input.trim().length >= 2) {
      trackInterest('search', { detail: { query: input.trim() }, dedupeKey: `search:${input.trim()}` })
      navigate({ q: input.trim(), skip: 0 })
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageTitle title="搜索" />
      <div className="text-center">
        <h1 className="text-2xl font-bold">搜索文章</h1>
        <p className="mt-1 text-sm text-muted-foreground">在精选文章的标题和摘要里检索，不含正文全文</p>
      </div>

      <div className="flex flex-wrap gap-2">
        <Input
          value={input}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') submit()
          }}
          placeholder="输入关键词，至少 2 个字符"
          className="min-w-[200px] flex-1"
        />
        <Select value={domainParam} onValueChange={(value) => navigate({ domain: value })}>
          <SelectTrigger className="w-40"><SelectValue placeholder="全部领域" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部领域</SelectItem>
            {(domains?.items ?? []).map((domain: any) => (
              <SelectItem key={domain.id} value={String(domain.id)}>{domain.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={sort} onValueChange={(value) => navigate({ sort: value })}>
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
            {total > items.length && `（已显示 ${items.length} 条）`}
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
                  <Button variant="outline" disabled={isFetchingNextPage} onClick={() => fetchNextPage()}>
                    {isFetchingNextPage ? '加载中...' : '加载更多'}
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
  return (
    <Suspense fallback={<div className="py-20 text-center text-muted-foreground">加载中...</div>}>
      <SearchInner />
    </Suspense>
  )
}
