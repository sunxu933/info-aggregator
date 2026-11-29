'use client'

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { useToast } from '@/components/ui/use-toast'
import apiClient from '@/lib/api'
import {
  Activity, Database, Server, Cpu, Clock, Zap, AlertTriangle,
  CheckCircle2, XCircle, AlertCircle, Bell, Newspaper,
} from 'lucide-react'
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend,
} from 'recharts'
import { formatDistanceToNow } from 'date-fns'
import { zhCN } from 'date-fns/locale'
import { parseApiDate } from '@/lib/time'

interface MetricResult { status: string; alarm: boolean; message?: string; [k: string]: any }
interface AlertItem {
  id: number; metric_key: string; severity: string; message: string;
  status: string; created_at: string; last_seen_at: string; resolved_at: string | null;
}
interface MonitorStatus {
  overall_status: string; checked_at: string | null; metrics: any;
  active_alerts: AlertItem[]; alert_count: number;
}

const STATUS_STYLE: Record<string, { color: string; icon: any; label: string }> = {
  healthy: { color: 'text-green-500', icon: CheckCircle2, label: '正常' },
  degraded: { color: 'text-yellow-500', icon: AlertCircle, label: '降级' },
  down: { color: 'text-red-500', icon: XCircle, label: '异常' },
  unknown: { color: 'text-gray-400', icon: AlertCircle, label: '未知' },
}

function StatusIcon({ status }: { status: string }) {
  const s = STATUS_STYLE[status] || STATUS_STYLE.unknown
  const Icon = s.icon
  return <Icon className={`h-5 w-5 ${s.color}`} />
}

function ServiceCard({ name, icon: Icon, result }: { name: string; icon: any; result: MetricResult | undefined }) {
  const status = result?.status || 'unknown'
  const st = STATUS_STYLE[status] || STATUS_STYLE.unknown
  const detail = result?.message
    || (result?.latency_ms != null ? `${result.latency_ms}ms`
    : result?.value != null ? `${(result.value * 100).toFixed(1)}%`
    : result?.today_count != null ? `今日 ${result.today_count} 篇`
    : result?.unacked != null ? `${result.unacked} 处理中`
    : status === 'healthy' ? '运行正常' : '—')
  return (
    <Card className="flex-1 min-w-[140px]">
      <CardContent className="pt-5 pb-4">
        <div className="flex items-center justify-between mb-2">
          <Icon className="h-4 w-4 text-muted-foreground" />
          <StatusIcon status={status} />
        </div>
        <p className="text-sm font-medium">{name}</p>
        <p className={`text-xs mt-0.5 ${st.color}`}>{st.label}</p>
        <p className="text-xs text-muted-foreground mt-1 truncate">{detail}</p>
      </CardContent>
    </Card>
  )
}

export function MonitorPanel({ compact = false }: { compact?: boolean }) {
  const qc = useQueryClient()
  const { toast } = useToast()
  const { data: status, isLoading, isError } = useQuery<MonitorStatus>({
    queryKey: ['monitor-status'],
    queryFn: () => apiClient.monitor.getMetrics(),
    refetchInterval: 30000,
    retry: 1,
  })
  // 告警列表 / overall_status / checked_at 只在 /monitor/status 返回
  // (/monitor/metrics 的顶层只有指标明细)。此前从 metrics 里读告警,
  // 读出来恒为空 —— 监控页永远"无活跃告警", 也无法确认告警。
  const { data: summary } = useQuery<MonitorStatus>({
    queryKey: ['monitor-summary'],
    queryFn: () => apiClient.monitor.getStatus(),
    refetchInterval: 30000,
    retry: 1,
  })
  const { data: historyData } = useQuery({
    queryKey: ['monitor-history'],
    queryFn: () => apiClient.monitor.getHistory(24),
    refetchInterval: 60000,
  })
  const ackMutation = useMutation({
    mutationFn: (id: number) => apiClient.monitor.ackAlert(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['monitor-status'] })
      void qc.invalidateQueries({ queryKey: ['monitor-summary'] })
    },
    onError: (err: any) => {
      // 确认失败不能静默：与其他面板保持同一套 toast 错误提示
      toast({
        title: '确认告警失败',
        description: err?.response?.data?.detail || err?.message || '未知错误',
        variant: 'destructive',
      })
    },
  })

  const m = status?.metrics || {}
  const infra = m.infrastructure || {}
  const fresh = m.freshness || {}
  const ext = m.external || {}
  const overall = summary?.overall_status || status?.overall_status || 'unknown'
  const oStyle = STATUS_STYLE[overall] || STATUS_STYLE.unknown
  const alertCount = summary?.alert_count ?? 0
  const checkedAtRaw = summary?.checked_at ?? status?.checked_at
  const checkedAt = checkedAtRaw
    ? formatDistanceToNow(parseApiDate(checkedAtRaw), { addSuffix: true, locale: zhCN })
    : '尚未巡检'

  const chartData = (historyData?.history || []).map((h: any) => ({
    time: parseApiDate(h.checked_at).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
    '采集成功率(1h)': h.values?.['fetch_success_rate'] != null ? +(h.values['fetch_success_rate'] * 100).toFixed(1) : null,
    '队列积压': h.values?.['queues'] ?? null,
    'LLM空分率': h.values?.['llm_failure_rate'] != null ? +(h.values['llm_failure_rate'] * 100).toFixed(1) : null,
    '信源失效率': h.values?.['source_failure_rate'] != null ? +(h.values['source_failure_rate'] * 100).toFixed(1) : null,
  }))
  const alerts = summary?.active_alerts || []

  return (
    <div className="space-y-6">
      {isError && (
        <Card>
          <CardContent className="flex items-center gap-3 py-5">
            <XCircle className="h-8 w-8 text-red-500" />
            <div>
              <p className="text-lg font-semibold">无法获取监控数据</p>
              <p className="text-sm text-muted-foreground">后端服务可能已离线。请检查 FastAPI 服务是否在运行。</p>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="flex items-center gap-4 py-5">
          <oStyle.icon className={`h-10 w-10 ${oStyle.color}`} />
          <div className="flex-1">
            <p className="text-lg font-semibold">系统状态: {oStyle.label}</p>
            <p className="text-sm text-muted-foreground">
              {alertCount ? `${alertCount} 项告警需要关注` : '所有服务运行正常'}
              {' · '}最后巡检 {checkedAt}
            </p>
          </div>
        </CardContent>
      </Card>

      {isLoading && <p className="text-muted-foreground text-sm">加载监控数据...</p>}

      <div>
        <h3 className="text-base font-semibold mb-3">基础设施</h3>
        <div className="flex flex-wrap gap-3">
          <ServiceCard name="PostgreSQL" icon={Database} result={infra.postgres} />
          <ServiceCard name="Redis" icon={Server} result={infra.redis} />
          <ServiceCard name="Celery Worker" icon={Cpu} result={infra.workers} />
          <ServiceCard name="Celery Beat" icon={Clock} result={infra.beat} />
        </div>
      </div>

      {!compact && (
        <>
          <div>
            <h3 className="text-base font-semibold mb-3">数据新鲜度</h3>
            <div className="flex flex-wrap gap-3">
              <ServiceCard name="最后采集" icon={Zap} result={fresh.last_fetch} />
              <ServiceCard name="最后评分" icon={Activity} result={fresh.last_score} />
              <ServiceCard name="今日产出" icon={Newspaper} result={fresh.throughput} />
            </div>
          </div>
          <div>
            <h3 className="text-base font-semibold mb-3">外部依赖</h3>
            <div className="flex flex-wrap gap-3">
              {/* 评分 LLM 的提供商随 settings.scoring_provider 切换 (GLM/DeepSeek/Kimi) */}
              <ServiceCard name="评分 LLM" icon={Zap} result={ext.scoring_llm ?? ext.deepseek} />
              <ServiceCard name="MiniMax (嵌入)" icon={Zap} result={ext.minimax} />
              <ServiceCard name="微信 API" icon={Zap} result={ext.wechat_api} />
            </div>
          </div>
        </>
      )}

      {chartData.length > 1 && (
        <div>
          <h3 className="text-base font-semibold mb-3">趋势 (24 小时)</h3>
          <Card>
            <CardContent className="pt-6">
              <ResponsiveContainer width="100%" height={280}>
                <LineChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
                  <XAxis dataKey="time" fontSize={11} interval="preserveStartEnd" />
                  <YAxis fontSize={11} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="采集成功率(1h)" stroke="#22c55e" dot={false} strokeWidth={2} connectNulls />
                  <Line type="monotone" dataKey="队列积压" stroke="#3b82f6" dot={false} strokeWidth={2} connectNulls />
                  <Line type="monotone" dataKey="LLM空分率" stroke="#eab308" dot={false} strokeWidth={2} connectNulls />
                  <Line type="monotone" dataKey="信源失效率" stroke="#ef4444" dot={false} strokeWidth={2} connectNulls />
                </LineChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        </div>
      )}

      <div>
        <h3 className="text-base font-semibold mb-3 flex items-center gap-2">
          <Bell className="h-5 w-5" /> 活跃告警
          {alertCount ? <Badge variant="destructive">{alertCount}</Badge> : null}
        </h3>
        <Card>
          <CardContent className="p-0">
            {alerts.length === 0 ? (
              <div className="flex items-center gap-2 p-6 text-muted-foreground">
                <CheckCircle2 className="h-5 w-5 text-green-500" /> 当前无活跃告警
              </div>
            ) : (
              <div className="divide-y">
                {alerts.map((a) => (
                  <div key={a.id} className="flex items-start gap-3 p-4">
                    <AlertTriangle className={`h-4 w-4 mt-0.5 ${a.severity === 'critical' ? 'text-red-500' : 'text-yellow-500'}`} />
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium">{a.message}</p>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        {a.metric_key} · {formatDistanceToNow(parseApiDate(a.last_seen_at), { addSuffix: true, locale: zhCN })}
                      </p>
                    </div>
                    <Button size="sm" variant="ghost" onClick={() => ackMutation.mutate(a.id)} disabled={ackMutation.isPending}>
                      确认
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
