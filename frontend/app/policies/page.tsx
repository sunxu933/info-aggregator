'use client'

import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ExternalLink, Filter, Landmark, RefreshCw } from 'lucide-react'
import apiClient from '@/lib/api'
import { formatDistanceToNow } from 'date-fns'
import { zhCN } from 'date-fns/locale'
import { parseApiDate } from '@/lib/time'
import { trackInterest } from '@/lib/track'

const ALL = 'all'

/** 时间范围快捷选项（天） */
const RANGES: { value: string; label: string; days?: number }[] = [
  { value: ALL, label: '全部时间' },
  { value: '7', label: '最近 7 天', days: 7 },
  { value: '30', label: '最近 30 天', days: 30 },
  { value: '90', label: '最近 90 天', days: 90 },
  { value: '365', label: '最近一年', days: 365 },
]

function formatDate(value?: string | null): string {
  if (!value) return '无日期'
  const d = parseApiDate(value)
  if (Number.isNaN(d.getTime())) return '无日期'
  return d.toLocaleDateString('zh-CN')
}

export default function PoliciesPage() {
  const [region, setRegion] = useState(ALL)
  const [docType, setDocType] = useState(ALL)
  const [authority, setAuthority] = useState(ALL)
  const [range, setRange] = useState(ALL)
  const [keyword, setKeyword] = useState('')
  const [appliedKeyword, setAppliedKeyword] = useState('')
  const [skip, setSkip] = useState(0)
  const limit = 20

  const { data: facets } = useQuery({
    queryKey: ['policy-facets'],
    queryFn: () => apiClient.policy.facets(),
  })

  const days = RANGES.find((r) => r.value === range)?.days

  const { data, isLoading, isError, error, isFetching, refetch } = useQuery({
    queryKey: ['policy-documents', region, docType, authority, range, appliedKeyword, skip],
    queryFn: () =>
      apiClient.policy.documents({
        ...(region !== ALL ? { region } : {}),
        ...(docType !== ALL ? { doc_type: docType } : {}),
        ...(authority !== ALL ? { authority } : {}),
        ...(days ? { days } : {}),
        ...(appliedKeyword ? { q: appliedKeyword } : {}),
        sort: 'published_at',
        skip,
        limit,
      }),
  })

  const items = data?.items ?? []
  const total = data?.total ?? 0
  const pages = data?.pages ?? 0
  const page = data?.page ?? 1

  function applyKeyword() {
    setSkip(0)
    setAppliedKeyword(keyword.trim())
  }

  function resetFilters() {
    setRegion(ALL)
    setDocType(ALL)
    setAuthority(ALL)
    setRange(ALL)
    setKeyword('')
    setAppliedKeyword('')
    setSkip(0)
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="text-center">
        <h1 className="flex items-center justify-center gap-2 text-2xl font-bold">
          <Landmark className="h-6 w-6 text-primary" />
          各地新政速览
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          按发布时间倒序 —— 跟踪新政要的是「最新」，不是「最相关」
        </p>
      </div>

      {/* 筛选器 */}
      <Card>
        <CardContent className="py-4">
          <div className="flex flex-wrap items-center gap-2">
            <Filter className="h-4 w-4 text-muted-foreground" />
            <Select
              value={region}
              onValueChange={(v) => { setRegion(v); setSkip(0) }}
            >
              <SelectTrigger className="w-32"><SelectValue placeholder="地区" /></SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>全部地区</SelectItem>
                {(facets?.regions ?? []).map((r: string) => (
                  <SelectItem key={r} value={r}>{r}</SelectItem>
                ))}
              </SelectContent>
            </Select>

            <Select
              value={docType}
              onValueChange={(v) => { setDocType(v); setSkip(0) }}
            >
              <SelectTrigger className="w-32"><SelectValue placeholder="文种" /></SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>全部文种</SelectItem>
                {(facets?.doc_types ?? []).map((t: string) => (
                  <SelectItem key={t} value={t}>{t}</SelectItem>
                ))}
              </SelectContent>
            </Select>

            <Select
              value={authority}
              onValueChange={(v) => { setAuthority(v); setSkip(0) }}
            >
              <SelectTrigger className="w-44"><SelectValue placeholder="发文机关" /></SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>全部机关</SelectItem>
                {(facets?.authorities ?? []).map((a: string) => (
                  <SelectItem key={a} value={a}>{a}</SelectItem>
                ))}
              </SelectContent>
            </Select>

            <Select
              value={range}
              onValueChange={(v) => { setRange(v); setSkip(0) }}
            >
              <SelectTrigger className="w-32"><SelectValue placeholder="时间" /></SelectTrigger>
              <SelectContent>
                {RANGES.map((r) => (
                  <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>
                ))}
              </SelectContent>
            </Select>

            <div className="flex gap-2">
              <Input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') applyKeyword() }}
                placeholder="标题 / 文号 / 机关"
                className="w-56"
              />
              <Button variant="outline" onClick={applyKeyword}>筛选</Button>
            </div>

            <Button variant="ghost" size="sm" onClick={resetFilters} className="ml-auto">
              <RefreshCw className="mr-1 h-3.5 w-3.5" />
              重置
            </Button>
          </div>
        </CardContent>
      </Card>

      {isLoading && (
        <Card><CardContent className="py-12 text-center text-muted-foreground">加载中...</CardContent></Card>
      )}

      {isError && (
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="font-medium text-red-600">加载失败</p>
            <p className="mt-1 text-sm text-red-500">{error?.message}</p>
          </CardContent>
        </Card>
      )}

      {!isLoading && !isError && (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-sm text-muted-foreground">
            <span>
              共 {total} 份政策文件
              {isFetching && <span className="ml-2">更新中…</span>}
            </span>
            {pages > 1 && (
              <span>第 {page} / {pages} 页</span>
            )}
          </div>

          {items.length === 0 ? (
            <Card><CardContent className="py-12 text-center text-muted-foreground">
              没有符合条件的政策文件
            </CardContent></Card>
          ) : (
            items.map((doc: any) => (
              <Card key={doc.id} className="hover:shadow-md transition-shadow">
                <CardContent className="py-4">
                  <a
                    href={doc.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={() => trackInterest('article_click', { articleId: Number(doc.id) })}
                    className="font-medium text-lg leading-snug hover:text-primary"
                  >
                    {doc.title}
                    <ExternalLink className="ml-1 inline h-3.5 w-3.5" />
                  </a>

                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    {doc.doc_type && <Badge className="text-xs">{doc.doc_type}</Badge>}
                    {doc.doc_region && (
                      <Badge variant="outline" className="text-xs">{doc.doc_region}</Badge>
                    )}
                    {doc.doc_number && (
                      <Badge variant="outline" className="text-xs font-mono">{doc.doc_number}</Badge>
                    )}
                    {doc.doc_issuing_authority && (
                      <Badge variant="outline" className="text-xs">{doc.doc_issuing_authority}</Badge>
                    )}
                    {doc.doc_effective_date && (
                      <Badge variant="outline" className="text-xs">
                        {doc.doc_effective_date} 起施行
                      </Badge>
                    )}
                  </div>

                  <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                    <span>{formatDate(doc.published_at)}</span>
                    {doc.source_name && <span>来源：{doc.source_name}</span>}
                    {doc.final_score !== null && doc.final_score !== undefined && (
                      <span>得分 {doc.final_score.toFixed(3)}</span>
                    )}
                  </div>
                </CardContent>
              </Card>
            ))
          )}

          {pages > 1 && (
            <div className="flex items-center justify-center gap-3 pt-2">
              <Button
                variant="outline"
                size="sm"
                disabled={skip === 0}
                onClick={() => setSkip(Math.max(0, skip - limit))}
              >
                上一页
              </Button>
              <span className="text-sm text-muted-foreground">{page} / {pages}</span>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= pages}
                onClick={() => setSkip(skip + limit)}
              >
                下一页
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
