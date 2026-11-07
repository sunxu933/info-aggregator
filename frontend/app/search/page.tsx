'use client'

import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { trackInterest } from '@/lib/track'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ArticleCard } from '@/components/article-card'
import apiClient from '@/lib/api'
import { Search as SearchIcon } from 'lucide-react'

export default function SearchPage() {
  const [input, setInput] = useState('')
  const [query, setQuery] = useState('')
  const [domainId, setDomainId] = useState<string>('all')

  const { data: domains } = useQuery({
    queryKey: ['search-domains'],
    // status=active: 归档域不出现在领域 chips (设置页保留全量)
    queryFn: () => apiClient.domains.list({ limit: 50, status: 'active' }),
  })

  const enabled = query.trim().length >= 2
  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['search-results', query, domainId],
    queryFn: () =>
      apiClient.content.search({
        q: query.trim(),
        ...(domainId !== 'all' ? { domain_id: Number(domainId) } : {}),
        limit: 50,
      }),
    enabled,
  })

  const items = data?.items ?? []

  function submit() {
    if (input.trim().length >= 2) {
      setQuery(input.trim())
      // 无感埋点: 搜索关键词反映近期关注点
      trackInterest('search', { detail: { query: input.trim() }, dedupeKey: `search:${input.trim()}` })
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="text-center">
        <h1 className="text-2xl font-bold">搜索文章</h1>
        <p className="mt-1 text-sm text-muted-foreground">按标题、摘要与正文检索已采集内容</p>
      </div>

      <div className="flex gap-2">
        <Input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') submit()
          }}
          placeholder="输入关键词，至少 2 个字符"
          className="flex-1"
        />
        <Select value={domainId} onValueChange={setDomainId}>
          <SelectTrigger className="w-40"><SelectValue placeholder="全部领域" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部领域</SelectItem>
            {(domains?.items ?? []).map((d: any) => (
              <SelectItem key={d.id} value={String(d.id)}>{d.name}</SelectItem>
            ))}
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
          <p className="text-sm text-muted-foreground">找到 {data?.total ?? items.length} 条结果</p>
          {items.length === 0 ? (
            <Card><CardContent className="py-12 text-center text-muted-foreground">未找到相关内容</CardContent></Card>
          ) : (
            items.map((article: any) => (
              <ArticleCard key={article.id ?? article.article_id} article={article} />
            ))
          )}
        </div>
      )}
    </div>
  )
}
