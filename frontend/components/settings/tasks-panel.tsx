'use client'

import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { DomainFilter } from '@/components/domain-filter'
import { useToast } from '@/components/ui/use-toast'
import apiClient from '@/lib/api'
import { PlayCircle, RefreshCw, Search, Star, Zap } from 'lucide-react'

/** 设置中心 - 采集与任务：手动触发 + 任务统计 + 维护 */
export function TasksPanel() {
  const { toast } = useToast()
  const queryClient = useQueryClient()
  const [domainId, setDomainId] = useState<number | null>(null)

  const { data: domains } = useQuery({
    queryKey: ['settings-domains-tasks'],
    queryFn: () => apiClient.domains.list(),
  })

  const { data: stats, refetch: refetchStats, isFetching } = useQuery({
    queryKey: ['settings-task-stats'],
    queryFn: () => apiClient.tasks.getStats(),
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
    },
    onError: (err: any) => {
      toast({
        title: '触发失败',
        description: err?.message || '未知错误',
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
      toast({ title: '重置失败', description: err?.message, variant: 'destructive' })
    },
  })

  const statCards = [
    { title: '任务总数', value: stats?.total_tasks ?? '-' },
    { title: '待处理', value: stats?.pending_tasks ?? '-' },
    { title: '运行中', value: stats?.running_tasks ?? '-' },
    { title: '已完成', value: stats?.completed_tasks ?? '-' },
    { title: '失败', value: stats?.failed_tasks ?? '-' },
  ]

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
          {domainId == null && (
            <p className="text-sm text-muted-foreground">请先选择一个领域</p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              onClick={() => triggerMutation.mutate({ kind: 'fetch' })}
              disabled={domainId == null || triggerMutation.isPending}
            >
              <PlayCircle className="mr-1 h-4 w-4" /> 立即采集
            </Button>
            <Button
              variant="secondary"
              onClick={() => triggerMutation.mutate({ kind: 'scoring' })}
              disabled={domainId == null || triggerMutation.isPending}
            >
              <Zap className="mr-1 h-4 w-4" /> 触发评分
            </Button>
            <Button
              variant="outline"
              onClick={() => triggerMutation.mutate({ kind: 'discovery' })}
              disabled={domainId == null || triggerMutation.isPending}
            >
              <Search className="mr-1 h-4 w-4" /> 触发信源发现
            </Button>
            <Button
              variant="outline"
              onClick={() => triggerMutation.mutate({ kind: 'top20' })}
              disabled={domainId == null || triggerMutation.isPending}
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
        <CardHeader><CardTitle className="text-base">维护</CardTitle></CardHeader>
        <CardContent>
          <Button
            variant="outline"
            className="border-red-200 text-red-600 hover:bg-red-50"
            onClick={() => resetMutation.mutate()}
            disabled={resetMutation.isPending}
          >
            {resetMutation.isPending ? '重置中...' : '重置卡死任务（超过 2 小时）'}
          </Button>
        </CardContent>
      </Card>
    </div>
  )
}
