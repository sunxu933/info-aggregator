'use client'

import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from '@/components/ui/table'
import { DomainFilter } from '@/components/domain-filter'
import { useToast } from '@/components/ui/use-toast'
import apiClient, { apiErrorMessage } from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import { parseApiDate } from '@/lib/time'
import { PlayCircle, RefreshCw, Search, Star, Zap } from 'lucide-react'

const TASK_STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  completed: { label: '已完成', cls: 'bg-green-100 text-green-700 border-green-200' },
  failed: { label: '失败', cls: 'bg-red-100 text-red-700 border-red-200' },
  running: { label: '运行中', cls: 'bg-blue-100 text-blue-700 border-blue-200' },
  pending: { label: '等待', cls: 'bg-gray-100 text-gray-600 border-gray-200' },
}

function formatDuration(startedAt?: string | null, completedAt?: string | null): string {
  if (!startedAt) return '—'
  const start = parseApiDate(startedAt)
  const end = completedAt ? parseApiDate(completedAt) : new Date()
  const sec = Math.max(0, Math.round((end.getTime() - start.getTime()) / 1000))
  if (sec < 90) return `${sec}s`
  return `${Math.floor(sec / 60)}m${sec % 60}s`
}

/** 设置中心 - 采集与任务：手动触发 + 任务统计 + 最近任务 + 维护 */
export function TasksPanel() {
  const { toast } = useToast()
  const queryClient = useQueryClient()
  const readOnly = useAuth().user?.role === 'demo'
  const [domainId, setDomainId] = useState<number | null>(null)

  const { data: domains } = useQuery({
    queryKey: ['settings-domains-tasks'],
    // 只列活跃域: 已归档域不应再被手动触发采集/评分
    queryFn: () => apiClient.domains.list({ limit: 50, status: 'active' }),
  })

  const { data: stats, refetch: refetchStats, isFetching } = useQuery({
    queryKey: ['settings-task-stats'],
    queryFn: () => apiClient.tasks.getStats(),
    refetchInterval: 30_000,
  })

  // 最近任务: 失败原因 (error_message) 是本列表存在的意义 —— 此前面板只有
  // 一个"失败 5441"总数, 看不到是什么任务、为什么失败
  const { data: recentTasks, refetch: refetchTasks, isFetching: fetchingTasks } = useQuery({
    queryKey: ['settings-recent-tasks'],
    queryFn: () => apiClient.tasks.list({ limit: 15 }),
    refetchInterval: 30_000,
  })

  const triggerMutation = useMutation({
    mutationFn: ({ kind }: { kind: 'fetch' | 'scoring' | 'discovery' | 'top20' }) => {
      if (domainId == null) {
        throw new Error('请先选择领域')
      }
      switch (kind) {
        case 'fetch':
          return apiClient.tasks.triggerFetch(domainId)
        case 'scoring':
          return apiClient.tasks.triggerScoring(domainId)
        case 'discovery':
          return apiClient.tasks.triggerDiscovery(domainId)
        case 'top20':
          return apiClient.admin.triggerTop20(domainId)
      }
    },
    onSuccess: (data: any, vars) => {
      toast({
        title: '任务已触发',
        description: `${data?.message ?? '已进入队列'}（任务 ${String(data?.task_id ?? '').slice(0, 8)}）`,
      })
      queryClient.invalidateQueries({ queryKey: ['settings-task-stats'] })
      queryClient.invalidateQueries({ queryKey: ['settings-recent-tasks'] })
    },
    onError: (err: any) => {
      toast({
        title: '触发失败',
        description: apiErrorMessage(err),
        variant: 'destructive',
      })
    },
  })

  const resetMutation = useMutation({
    mutationFn: () => apiClient.admin.resetStuckTasks(),
    onSuccess: (data: any) => {
      toast({ title: '重置完成', description: data?.message ?? '已重置超时任务' })
    },
    onError: (err: any) => {
      toast({ title: '重置失败', description: apiErrorMessage(err), variant: 'destructive' })
    },
  })

  const statCards = [
    { title: '任务总数', value: stats?.total_tasks ?? '-' },
    { title: '待处理', value: stats?.pending_tasks ?? '-' },
    { title: '运行中', value: stats?.running_tasks ?? '-' },
    { title: '已完成', value: stats?.completed_tasks ?? '-' },
    { title: '失败', value: stats?.failed_tasks ?? '-' },
  ]

  const domainMap = new Map<number, string>(
    (domains?.items ?? []).map((d: any) => [d.id, d.name] as [number, string]),
  )
  const taskItems = recentTasks?.items ?? []

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">采集与任务</h1>
        <p className="text-sm text-muted-foreground">手动触发采集、评分与发现，查看任务状态</p>
      </div>

      <Card>
        <CardHeader><CardTitle className="text-base">手动触发（选择领域）</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <DomainFilter
            domains={(domains?.items ?? []).map((d: any) => ({ id: d.id, name: d.name }))}
            value={domainId}
            onChange={setDomainId}
          />
          {readOnly && (
            <p className="text-sm text-muted-foreground">当前为只读账号，不能触发采集、评分或维护任务。</p>
          )}
          {domainId == null && !readOnly && (
            <p className="text-sm text-muted-foreground">请先选择一个领域</p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              onClick={() => triggerMutation.mutate({ kind: 'fetch' })}
              disabled={readOnly || domainId == null || triggerMutation.isPending}
            >
              <PlayCircle className="mr-1 h-4 w-4" /> 立即采集
            </Button>
            <Button
              variant="secondary"
              onClick={() => triggerMutation.mutate({ kind: 'scoring' })}
              disabled={readOnly || domainId == null || triggerMutation.isPending}
            >
              <Zap className="mr-1 h-4 w-4" /> 触发评分
            </Button>
            <Button
              variant="outline"
              onClick={() => triggerMutation.mutate({ kind: 'discovery' })}
              disabled={readOnly || domainId == null || triggerMutation.isPending}
            >
              <Search className="mr-1 h-4 w-4" /> 触发信源发现
            </Button>
            <Button
              variant="outline"
              onClick={() => triggerMutation.mutate({ kind: 'top20' })}
              disabled={readOnly || domainId == null || triggerMutation.isPending}
            >
              <Star className="mr-1 h-4 w-4" /> 生成 Top20
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle className="text-base">最近任务统计</CardTitle>
          <Button variant="outline" size="sm" onClick={() => refetchStats()} disabled={isFetching}>
            <RefreshCw className={`h-3.5 w-3.5 mr-1 ${isFetching ? 'animate-spin' : ''}`} />
            刷新
          </Button>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
            {statCards.map((s) => (
              <div key={s.title} className="rounded-lg border border-border p-3">
                <div className="text-xs text-muted-foreground">{s.title}</div>
                <div className="mt-1 text-2xl font-bold">{s.value}</div>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle className="text-base">最近任务</CardTitle>
          <Button variant="outline" size="sm" onClick={() => refetchTasks()} disabled={fetchingTasks}>
            <RefreshCw className={`h-3.5 w-3.5 mr-1 ${fetchingTasks ? 'animate-spin' : ''}`} />
            刷新
          </Button>
        </CardHeader>
        <CardContent className="p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>状态</TableHead>
                <TableHead>类型</TableHead>
                <TableHead>领域</TableHead>
                <TableHead>开始</TableHead>
                <TableHead>耗时</TableHead>
                <TableHead>详情 / 失败原因</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {taskItems.length === 0 ? (
                <TableRow>
                  <TableCell colSpan={6} className="py-8 text-center text-muted-foreground">
                    暂无任务记录
                  </TableCell>
                </TableRow>
              ) : (
                taskItems.map((t: any) => {
                  const st = TASK_STATUS_BADGE[t.status] ?? TASK_STATUS_BADGE.pending
                  return (
                    <TableRow key={t.id}>
                      <TableCell>
                        <Badge variant="outline" className={st.cls}>{st.label}</Badge>
                      </TableCell>
                      <TableCell className="text-muted-foreground">{t.task_type}</TableCell>
                      <TableCell className="text-muted-foreground">
                        {t.domain_id ? domainMap.get(t.domain_id) ?? `#${t.domain_id}` : '—'}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {t.started_at
                          ? parseApiDate(t.started_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
                          : '—'}
                      </TableCell>
                      <TableCell className="text-muted-foreground">
                        {formatDuration(t.started_at, t.completed_at)}
                      </TableCell>
                      <TableCell className="max-w-[320px]">
                        {t.status === 'failed' && t.error_message ? (
                          <span className="text-xs text-red-600 line-clamp-2" title={t.error_message}>
                            {t.error_message}
                          </span>
                        ) : (
                          <span className="text-xs text-muted-foreground">
                            {t.result ? JSON.stringify(t.result).slice(0, 60) : '—'}
                          </span>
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

      <Card>
        <CardHeader><CardTitle className="text-base">维护</CardTitle></CardHeader>
        <CardContent>
          <Button
            variant="outline"
            className="border-red-200 text-red-600 hover:bg-red-50"
            onClick={() => resetMutation.mutate()}
            disabled={readOnly || resetMutation.isPending}
          >
            {resetMutation.isPending ? '重置中...' : '重置卡死任务（超过 2 小时）'}
          </Button>
        </CardContent>
      </Card>
    </div>
  )
}
