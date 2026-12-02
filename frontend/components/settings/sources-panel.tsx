'use client'

import { useEffect, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, Pencil, Trash2, RefreshCw, ExternalLink, Pause, Play, Zap } from 'lucide-react'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { useToast } from '@/components/ui/use-toast'
import apiClient from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import { parseApiDate } from '@/lib/time'

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  active: { label: '活跃', cls: 'bg-green-100 text-green-700 border-green-200' },
  suspended: { label: '暂停', cls: 'bg-yellow-100 text-yellow-700 border-yellow-200' },
  quarantined: { label: '已隔离', cls: 'bg-red-100 text-red-700 border-red-200' },
  inactive: { label: '停用', cls: 'bg-gray-100 text-gray-600 border-gray-200' },
  validating: { label: '验证中', cls: 'bg-blue-100 text-blue-700 border-blue-200' },
  deleted: { label: '已删除', cls: 'bg-gray-100 text-gray-400 border-gray-200' },
}

/** 设置中心 - 信源管理：跨领域信源表格 + 创建/编辑/删除 */
export function SourcesPanel({ initialDomainId = null }: { initialDomainId?: number | null }) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const readOnly = useAuth().user?.role === 'demo'

  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  const [domainFilter, setDomainFilter] = useState<string>(
    initialDomainId != null ? String(initialDomainId) : 'all',
  )
  const [showInactive, setShowInactive] = useState(false)
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<any | null>(null)
  const [deleting, setDeleting] = useState<any | null>(null)
  const pageSize = 50

  useEffect(() => {
    const timer = setTimeout(() => {
      setPage(0)
      setQuery(search.trim())
    }, 300)
    return () => clearTimeout(timer)
  }, [search])

  const { data: domains } = useQuery({
    queryKey: ['settings-domains-meta'],
    queryFn: () => apiClient.domains.list(),
  })

  const { data: sources, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['settings-sources', domainFilter, showInactive, query, page],
    queryFn: () =>
      apiClient.sources.list({
        ...(domainFilter !== 'all' ? { domain_id: Number(domainFilter) } : {}),
        ...(showInactive ? {} : { is_active: true }),
        ...(query ? { q: query } : {}),
        skip: page * pageSize,
        limit: pageSize,
      }),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiClient.sources.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['settings-sources'] })
      toast({ title: '信源已删除' })
    },
    onError: (err: any) => {
      toast({
        title: '删除失败',
        description: err?.response?.data?.detail || err?.message || '未知错误',
        variant: 'destructive',
      })
    },
  })

  // 暂停/恢复采集: is_active 是调度开关 (调度器只抓 is_active 且 status=active 的源)
  const toggleActiveMutation = useMutation({
    mutationFn: (s: any) => apiClient.sources.update(s.id, { is_active: !s.is_active }),
    onSuccess: (_data, s: any) => {
      queryClient.invalidateQueries({ queryKey: ['settings-sources'] })
      toast({ title: s.is_active ? '已暂停采集' : '已恢复采集' })
    },
    onError: (err: any) => {
      toast({
        title: '操作失败',
        description: err?.response?.data?.detail || err?.message || '未知错误',
        variant: 'destructive',
      })
    },
  })

  // 单源测试抓取: 真实进抓取队列走一遍
  const testFetchMutation = useMutation({
    mutationFn: (s: any) => apiClient.sources.triggerFetch(s.id),
    onSuccess: (data: any) => {
      toast({
        title: '测试抓取已加入队列',
        description: `${data?.message ?? '稍后在任务列表查看结果'}（任务 ${String(data?.task_id ?? '').slice(0, 8)}）`,
      })
    },
    onError: (err: any) => {
      toast({
        title: '触发失败',
        description: err?.response?.data?.detail || err?.message || '未知错误',
        variant: 'destructive',
      })
    },
  })

  const items = sources?.items ?? []
  const total = sources?.total ?? 0
  const pages = Math.ceil(total / pageSize)
  const domainMap = new Map<number, string>(
    (domains?.items ?? []).map((d: any) => [d.id, d.name] as [number, string]),
  )

  return (
    <div className="space-y-5">
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-2xl font-bold">信源管理</h1>
          <p className="text-sm text-muted-foreground">跨领域查看与维护全部信源</p>
        </div>
        {readOnly ? (
          <p className="max-w-xs text-right text-sm text-muted-foreground">只读账号不能修改信源或启动采集。</p>
        ) : (
          <Button onClick={() => { setEditing(null); setDialogOpen(true) }}>
            <Plus className="h-4 w-4 mr-1" /> 添加信源
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <Input
          placeholder="搜索信源名称或 URL"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="max-w-xs"
        />
        <Select
          value={domainFilter}
          onValueChange={(value) => { setDomainFilter(value); setPage(0) }}
        >
          <SelectTrigger className="w-44"><SelectValue placeholder="全部领域" /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">全部领域</SelectItem>
            {(domains?.items ?? []).map((d: any) => (
              <SelectItem key={d.id} value={String(d.id)}>{d.name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <label className="flex items-center gap-2 text-sm text-muted-foreground cursor-pointer">
          <input
            type="checkbox"
            checked={showInactive}
            onChange={(e) => { setShowInactive(e.target.checked); setPage(0) }}
            className="accent-primary"
          />
          显示停用
        </label>
        <Button variant="outline" size="sm" onClick={() => refetch()} disabled={isFetching}>
          <RefreshCw className={`h-3.5 w-3.5 mr-1 ${isFetching ? 'animate-spin' : ''}`} />
          刷新
        </Button>
      </div>

      {isLoading ? (
        <Card><CardContent className="py-12 text-center text-muted-foreground">加载中...</CardContent></Card>
      ) : isError ? (
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">加载信源失败</p>
            <p className="text-sm text-red-500 mt-1">{error?.message}</p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="p-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>信源名称</TableHead>
                    <TableHead>领域</TableHead>
                    <TableHead>类型/策略</TableHead>
                    <TableHead>状态</TableHead>
                    <TableHead>健康</TableHead>
                    <TableHead>最近抓取</TableHead>
                    <TableHead className="text-right">操作</TableHead>
                  </TableRow>
                </TableHeader>
              <TableBody>
                {items.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={7} className="py-10 text-center text-muted-foreground">
                      暂无信源
                    </TableCell>
                  </TableRow>
                ) : (
                  items.map((s: any) => {
                    const st = STATUS_BADGE[s.status] ?? STATUS_BADGE.inactive
                    return (
                      <TableRow key={s.id}>
                        <TableCell className="font-medium max-w-[260px]">
                          <div className="truncate">{s.name}</div>
                          <a
                            href={s.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs text-muted-foreground truncate flex items-center gap-1 hover:text-primary"
                          >
                            {s.url}
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        </TableCell>
                        <TableCell>{domainMap.get(s.domain_id) ?? `#${s.domain_id}`}</TableCell>
                        <TableCell className="text-muted-foreground">
                          {s.source_type} · {s.fetch_strategy}
                        </TableCell>
                        <TableCell>
                          <Badge variant="outline" className={st.cls}>{st.label}</Badge>
                          {/* status 与 is_active 是两回事: 生产上大量源 status=active
                              但调度已关 (is_active=false), 只看 status 会误判为健康 */}
                          <div className="mt-0.5 text-xs text-muted-foreground">
                            {s.is_active ? '调度: 开' : '调度: 关'}
                          </div>
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {/* 抓取成功率 (0-1) 与连续失败次数 —— 停源/换源的依据 */}
                          <div>
                            {s.crawl_success_rate != null
                              ? `${Math.round(s.crawl_success_rate * 100)}%`
                              : '—'}
                            {(s.consecutive_failures ?? 0) > 0 && (
                              <span className="ml-1.5 text-xs text-red-600">
                                连败×{s.consecutive_failures}
                              </span>
                            )}
                          </div>
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {s.last_fetch_at
                            ? parseApiDate(s.last_fetch_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
                            : '从未'}
                        </TableCell>
                        <TableCell className="text-right whitespace-nowrap">
                          {readOnly ? <span className="text-xs text-muted-foreground">只读</span> : (
                          <>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8"
                            aria-label="测试抓取"
                            title="测试抓取"
                            disabled={testFetchMutation.isPending}
                            onClick={() => testFetchMutation.mutate(s)}
                          >
                            <Zap className="h-4 w-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8"
                            aria-label={s.is_active ? '暂停采集' : '恢复采集'}
                            title={s.is_active ? '暂停采集' : '恢复采集'}
                            disabled={toggleActiveMutation.isPending}
                            onClick={() => toggleActiveMutation.mutate(s)}
                          >
                            {s.is_active ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8"
                            aria-label="编辑信源"
                            onClick={() => { setEditing(s); setDialogOpen(true) }}
                          >
                            <Pencil className="h-4 w-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8 text-red-600"
                            aria-label="删除信源"
                            onClick={() => setDeleting(s)}
                          >
                            <Trash2 className="h-4 w-4" />
                          </Button>
                          </>
                          )}
                        </TableCell>
                      </TableRow>
                    )
                  })
                )}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {pages > 1 && (
        <div className="flex items-center justify-center gap-3">
          <Button
            variant="outline"
            size="sm"
            disabled={page === 0 || isFetching}
            onClick={() => setPage((value) => Math.max(0, value - 1))}
          >
            上一页
          </Button>
          <span className="text-sm text-muted-foreground">第 {page + 1} / {pages} 页，共 {total} 个信源</span>
          <Button
            variant="outline"
            size="sm"
            disabled={page + 1 >= pages || isFetching}
            onClick={() => setPage((value) => value + 1)}
          >
            下一页
          </Button>
        </div>
      )}

      {dialogOpen && (
        <SourceDialog
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          editing={editing}
          domains={(domains?.items ?? []).map((d: any) => ({ id: d.id, name: d.name }))}
          onSaved={() => {
            queryClient.invalidateQueries({ queryKey: ['settings-sources'] })
            setDialogOpen(false)
          }}
        />
      )}

      {/* 删除确认: 删除按钮紧挨编辑按钮, 误触代价高, 与领域删除保持一致的二次确认 */}
      <Dialog open={!!deleting} onOpenChange={(o) => { if (!o) setDeleting(null) }}>
        <DialogContent className="sm:max-w-[420px]">
          <DialogHeader>
            <DialogTitle>确认删除信源</DialogTitle>
            <DialogDescription>
              确定要删除信源「{deleting?.name || ''}」吗？删除后不再采集，此操作不可撤销。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleting(null)}>取消</Button>
            <Button
              variant="destructive"
              onClick={() => {
                if (deleting) deleteMutation.mutate(deleting.id)
                setDeleting(null)
              }}
            >
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

function SourceDialog({
  open,
  onOpenChange,
  editing,
  domains,
  onSaved,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  editing: any | null
  domains: Array<{ id: number; name: string }>
  onSaved: () => void
}) {
  const { toast } = useToast()
  const queryClient = useQueryClient()
  const [form, setForm] = useState({
    domain_id: editing?.domain_id ?? domains[0]?.id ?? '',
    name: editing?.name ?? '',
    url: editing?.url ?? '',
    rss_url: editing?.rss_url ?? '',
    fetch_strategy: editing?.fetch_strategy ?? 'rss',
    source_type: editing?.source_type ?? 'news',
  })

  const saveMutation = useMutation({
    mutationFn: () => {
      const payload = {
        domain_id: Number(form.domain_id),
        name: form.name,
        url: form.url,
        rss_url: form.rss_url || null,
        fetch_strategy: form.fetch_strategy,
        source_type: form.source_type,
      }
      return editing
        ? apiClient.sources.update(editing.id, payload)
        : apiClient.sources.create(payload)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['settings-sources'] })
      toast({ title: editing ? '信源已更新' : '信源已创建' })
      onSaved()
    },
    onError: (err: any) => {
      toast({
        title: '保存失败',
        description: err?.response?.data?.detail || err?.message || '未知错误',
        variant: 'destructive',
      })
    },
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{editing ? '编辑信源' : '添加信源'}</DialogTitle>
          <DialogDescription>填写信源信息，保存后纳入采集调度。</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-2">
            <Label>所属领域</Label>
            <Select
              value={String(form.domain_id)}
              onValueChange={(v) => setForm((f) => ({ ...f, domain_id: v }))}
            >
              <SelectTrigger className="w-full"><SelectValue placeholder="选择领域" /></SelectTrigger>
              <SelectContent>
                {domains.map((d) => (
                  <SelectItem key={d.id} value={String(d.id)}>{d.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label>名称</Label>
            <Input value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} placeholder="信源名称" />
          </div>
          <div className="space-y-2">
            <Label>URL</Label>
            <Input value={form.url} onChange={(e) => setForm((f) => ({ ...f, url: e.target.value }))} placeholder="https://example.com" />
          </div>
          <div className="space-y-2">
            <Label>RSS URL（可选）</Label>
            <Input value={form.rss_url} onChange={(e) => setForm((f) => ({ ...f, rss_url: e.target.value }))} placeholder="https://example.com/feed" />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label>抓取策略</Label>
              <Select value={form.fetch_strategy} onValueChange={(v) => setForm((f) => ({ ...f, fetch_strategy: v }))}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="rss">rss</SelectItem>
                  <SelectItem value="web_scrape">web_scrape</SelectItem>
                  <SelectItem value="search">search</SelectItem>
                  <SelectItem value="api">api</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label>来源类型</Label>
              <Select value={form.source_type} onValueChange={(v) => setForm((f) => ({ ...f, source_type: v }))}>
                <SelectTrigger className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {/* web 是发现流水线写入的主流类型 (生产 1946 个源里 1616 个),
                      缺了它编辑 web 源时下拉为空、新建时选不到 */}
                  <SelectItem value="web">web</SelectItem>
                  <SelectItem value="news">news</SelectItem>
                  <SelectItem value="blog">blog</SelectItem>
                  <SelectItem value="rss">rss</SelectItem>
                  <SelectItem value="academic">academic</SelectItem>
                  <SelectItem value="social">social</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button
            onClick={() => saveMutation.mutate()}
            disabled={saveMutation.isPending || !form.name || !form.url || !form.domain_id}
          >
            {saveMutation.isPending ? '保存中...' : '保存'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
