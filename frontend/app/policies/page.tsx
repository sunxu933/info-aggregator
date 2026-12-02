'use client'

import { Suspense, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { useQuery } from '@tanstack/react-query'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { PageTitle } from '@/components/page-title'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ExternalLink, Filter, Landmark, RefreshCw } from 'lucide-react'
import apiClient from '@/lib/api'
import { formatDistanceToNow } from 'date-fns'
import { zhCN } from 'date-fns/locale'
import { parseApiDate } from '@/lib/time'
import { trackInterest } from '@/lib/track'
import { useToast } from '@/components/ui/use-toast'

const ALL = 'all'

/** 时间范围快捷选项（天） */
const RANGES: { value: string; label: string; days?: number }[] = [
  { value: ALL, label: '全部时间' },
  { value: '7', label: '最近 7 天', days: 7 },
  { value: '30', label: '最近 30 天', days: 30 },
  { value: '90', label: '最近 90 天', days: 90 },
  { value: '365', label: '最近一年', days: 365 },
]

const EXPORT_MAX = 1000

function formatPolicyTime(value?: string | null, estimated?: boolean): string {
  if (!value) return estimated ? '收录时间未知' : '发布时间未知'
  const parsed = parseApiDate(value)
  if (Number.isNaN(parsed.getTime())) return estimated ? '收录时间未知' : '发布时间未知'
  const relative = formatDistanceToNow(parsed, { addSuffix: true, locale: zhCN })
  return estimated ? `收录于 ${relative}` : relative
}

function PoliciesInner() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const { toast } = useToast()
  // 筛选条件全部以 URL 为事实源: 可分享、可后退、刷新不丢
  const region = searchParams.get('region') ?? ALL
  const docType = searchParams.get('doc_type') ?? ALL
  const authority = searchParams.get('authority') ?? ALL
  const range = searchParams.get('range') ?? ALL
  const keyword = searchParams.get('q') ?? ''
  const skip = Math.max(0, parseInt(searchParams.get('skip') ?? '0', 10) || 0)
  const limit = 20

  const [keywordInput, setKeywordInput] = useState(keyword)
  const [lastKeyword, setLastKeyword] = useState(keyword)
  const [exporting, setExporting] = useState(false)
  // URL 上的关键词变化 (重置/后退) 时同步回输入框
  if (lastKeyword !== keyword) {
    setLastKeyword(keyword)
    setKeywordInput(keyword)
  }

  const { data: facets } = useQuery({
    queryKey: ['policy-facets'],
    queryFn: () => apiClient.policy.facets(),
  })

  const days = RANGES.find((r) => r.value === range)?.days

  const { data, isLoading, isError, error, isFetching, refetch } = useQuery({
    queryKey: ['policy-documents', region, docType, authority, range, keyword, skip],
    queryFn: () =>
      apiClient.policy.documents({
        ...(region !== ALL ? { region } : {}),
        ...(docType !== ALL ? { doc_type: docType } : {}),
        ...(authority !== ALL ? { authority } : {}),
        ...(days ? { days } : {}),
        ...(keyword ? { q: keyword } : {}),
        sort: 'published_at',
        skip,
        limit,
      }),
    placeholderData: (prev: any) => prev,
  })

  const items = data?.items ?? []
  const total = data?.total ?? 0
  const pages = data?.pages ?? 0
  const page = data?.page ?? 1

  function navigate(next: { region?: string; doc_type?: string; authority?: string; range?: string; q?: string; skip?: number }) {
    const params = new URLSearchParams()
    const n = {
      region: next.region ?? region,
      doc_type: next.doc_type ?? docType,
      authority: next.authority ?? authority,
      range: next.range ?? range,
      q: next.q ?? keyword,
      // 筛选变化一律回第一页; 显式传 skip 才翻页
      skip: next.skip ?? 0,
    }
    if (n.region !== ALL) params.set('region', n.region)
    if (n.doc_type !== ALL) params.set('doc_type', n.doc_type)
    if (n.authority !== ALL) params.set('authority', n.authority)
    if (n.range !== ALL) params.set('range', n.range)
    if (n.q) params.set('q', n.q)
    if (n.skip > 0) params.set('skip', String(n.skip))
    router.replace(`/policies${params.toString() ? `?${params.toString()}` : ''}`)
  }

  /** 与列表查询完全同一组筛选条件, 逐页拉满 EXPORT_MAX 条导出 */
  async function exportCsv() {
    setExporting(true)
    try {
      const base = {
        ...(region !== ALL ? { region } : {}),
        ...(docType !== ALL ? { doc_type: docType } : {}),
        ...(authority !== ALL ? { authority } : {}),
        ...(days ? { days } : {}),
        ...(keyword ? { q: keyword } : {}),
        sort: 'published_at' as const,
      }
      const rows: any[] = []
      for (let p = 0; p * 100 < EXPORT_MAX; p++) {
        const res = await apiClient.policy.documents({ ...base, skip: p * 100, limit: 100 })
        const batch = res?.items ?? []
        rows.push(...batch)
        if (batch.length < 100 || rows.length >= (res?.total ?? 0)) break
      }
      if (rows.length === 0) {
        toast({ title: '没有可导出的数据' })
        return
      }
      const header = ['标题', '文号', '文种', '地区', '发文机关', '施行日期', '发布时间', '来源', '链接']
      const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`
      const lines = [
        header.join(','),
        ...rows.map((d) =>
          [d.title, d.doc_number, d.doc_type, d.doc_region, d.doc_issuing_authority, d.doc_effective_date, d.published_at, d.source_name, d.url]
            .map(esc)
            .join(','),
        ),
      ]
      // BOM: 让 Excel 识别 UTF-8 中文
      const blob = new Blob(['\ufeff' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8' })
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `新政速览_${new Date().toISOString().slice(0, 10)}.csv`
      a.click()
      URL.revokeObjectURL(a.href)
      toast({ title: `已导出 ${rows.length} 份文件` })
    } catch {
      toast({ title: '导出失败，请稍后重试', variant: 'destructive' })
    } finally {
      setExporting(false)
    }
  }

  function resetFilters() {
    setKeywordInput('')
    router.replace('/policies')
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageTitle title="新政速览" />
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
              onValueChange={(v) => navigate({ region: v })}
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
              onValueChange={(v) => navigate({ doc_type: v })}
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
              onValueChange={(v) => navigate({ authority: v })}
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
              onValueChange={(v) => navigate({ range: v })}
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
                value={keywordInput}
                onChange={(e) => setKeywordInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') navigate({ q: keywordInput.trim() }) }}
                placeholder="标题 / 文号 / 机关"
                className="w-56"
              />
              <Button variant="outline" onClick={() => navigate({ q: keywordInput.trim() })}>筛选</Button>
            </div>

            <div className="ml-auto flex items-center gap-2">
              <Button variant="outline" size="sm" onClick={exportCsv} disabled={exporting}>
                {exporting ? '导出中...' : '导出 CSV'}
              </Button>
              <Button variant="ghost" size="sm" onClick={resetFilters}>
                <RefreshCw className="mr-1 h-3.5 w-3.5" />
                重置
              </Button>
            </div>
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
                  {/* 主链接进站内详情页 (本地快照可读, 不丢上下文); 原网站作辅助入口 */}
                  <a
                    href={`/articles/${doc.id}`}
                    onClick={() => trackInterest('article_click', { articleId: Number(doc.id) })}
                    className="block font-medium text-lg leading-snug hover:text-primary"
                  >
                    {doc.title}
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
                    <span>{formatPolicyTime(doc.published_at, doc.published_at_estimated)}</span>
                    {doc.source_name && <span>来源：{doc.source_name}</span>}
                    <a
                      href={doc.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 hover:text-primary hover:underline"
                    >
                      原文链接
                      <ExternalLink className="h-3 w-3" />
                    </a>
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
                disabled={skip === 0 || isFetching}
                onClick={() => navigate({ skip: Math.max(0, skip - limit) })}
              >
                上一页
              </Button>
              <span className="text-sm text-muted-foreground">{page} / {pages}</span>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= pages || isFetching}
                onClick={() => navigate({ skip: skip + limit })}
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

export default function PoliciesPage() {
  // useSearchParams 需要 Suspense 边界 (Next 14 对静态预渲染页面的要求)
  return (
    <Suspense fallback={<div className="py-20 text-center text-muted-foreground">加载中...</div>}>
      <PoliciesInner />
    </Suspense>
  )
}
