'use client'

import Link from 'next/link'
import { useQuery } from '@tanstack/react-query'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import apiClient from '@/lib/api'
import { parseApiDate } from '@/lib/time'
import { Activity, Database, Globe, Newspaper, Zap } from 'lucide-react'

/** 设置中心 - 概览：系统统计 + 按领域统计 + 快速操作 + 系统信息 */
export function OverviewPanel() {
  const { data: overview, isLoading, isError, error } = useQuery({
    queryKey: ['settings-overview'],
    queryFn: () => apiClient.analytics.getOverview(),
  })
  const statsData = overview?.stats ?? overview
  // 每个领域的产出: /analytics/overview 已返回 domains[] —— 此前页面只用了 4 个总数
  const domainRows: Array<{
    domain_id: number
    domain_name: string
    source_count: number
    article_count: number
    last_activity: string | null
  }> = [...(overview?.domains ?? [])].sort(
    (a: any, b: any) => (b.article_count ?? 0) - (a.article_count ?? 0),
  )

  const stats = [
    { title: '总领域数', value: statsData?.total_domains ?? '-', icon: Globe, description: '已配置的资讯领域' },
    { title: '信源总数', value: statsData?.total_sources ?? '-', icon: Database, description: '已收录的信源（含已隔离）' },
    { title: '最近 24 小时', value: statsData?.articles_last_24h ?? '-', icon: Newspaper, description: '最近 24 小时入库的文章数' },
    { title: '文章总量', value: statsData?.total_articles ?? '-', icon: Zap, description: '系统累计文章数' },
  ]

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">概览</h1>
        <p className="text-sm text-muted-foreground">系统统计、运行信息与快速操作</p>
      </div>

      {isError && (
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">⚠️ 后端连接异常</p>
            <p className="text-sm text-red-500 mt-1">{error?.message}</p>
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {stats.map((stat) => (
          <Card key={stat.title}>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">{stat.title}</CardTitle>
              <stat.icon className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">{isLoading ? '...' : stat.value}</div>
              <p className="text-xs text-muted-foreground mt-1">{stat.description}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardHeader><CardTitle>按领域</CardTitle></CardHeader>
        <CardContent className="p-0">
          {domainRows.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">
              {isLoading ? '加载中...' : '暂无领域数据'}
            </p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs text-muted-foreground">
                  <th className="px-6 py-2 font-medium">领域</th>
                  <th className="px-4 py-2 font-medium">信源</th>
                  <th className="px-4 py-2 font-medium">累计文章</th>
                  <th className="px-6 py-2 font-medium">最近活动</th>
                </tr>
              </thead>
              <tbody>
                {domainRows.map((d) => (
                  <tr key={d.domain_id} className="border-b last:border-0">
                    <td className="px-6 py-2.5">
                      <Link
                        href={`/domains/${d.domain_id}`}
                        className="font-medium hover:text-primary hover:underline"
                      >
                        {d.domain_name}
                      </Link>
                    </td>
                    <td className="px-4 py-2.5 text-muted-foreground">{d.source_count}</td>
                    <td className="px-4 py-2.5 text-muted-foreground">{d.article_count}</td>
                    <td className="px-6 py-2.5 text-muted-foreground">
                      {d.last_activity
                        ? parseApiDate(d.last_activity).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
                        : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader><CardTitle>快速操作</CardTitle></CardHeader>
          <CardContent className="space-y-2">
            <Link href="/settings?tab=domains" className="block p-3 rounded-lg hover:bg-accent transition-colors">
              <div className="font-medium">领域管理</div>
              <div className="text-sm text-muted-foreground">创建、编辑与配置资讯领域</div>
            </Link>
            <Link href="/settings?tab=sources" className="block p-3 rounded-lg hover:bg-accent transition-colors">
              <div className="font-medium">信源管理</div>
              <div className="text-sm text-muted-foreground">维护信源、查看健康状态</div>
            </Link>
            <Link href="/settings?tab=tasks" className="block p-3 rounded-lg hover:bg-accent transition-colors">
              <div className="font-medium">采集与任务</div>
              <div className="text-sm text-muted-foreground">手动触发采集、评分与发现</div>
            </Link>
            <Link href="/settings?tab=monitor" className="block p-3 rounded-lg hover:bg-accent transition-colors">
              <div className="font-medium">系统监控</div>
              <div className="text-sm text-muted-foreground">平台健康状态与实时告警</div>
            </Link>
            <a
              href={`${(process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1').replace(/\/api\/v1\/?$/, '')}/docs`}
              target="_blank"
              rel="noopener noreferrer"
              className="block p-3 rounded-lg hover:bg-accent transition-colors"
            >
              <div className="font-medium">API文档</div>
              <div className="text-sm text-muted-foreground">查看后端API文档</div>
            </a>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle>系统信息</CardTitle></CardHeader>
          <CardContent className="space-y-4 text-sm">
            <div className="flex justify-between"><span className="text-muted-foreground">版本:</span><span>0.1.0</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">后端API:</span><span>{process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'}</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">数据库:</span><span>PostgreSQL + pgvector</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">缓存:</span><span>Redis</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">模型:</span><span>由后端环境配置</span></div>
          </CardContent>
        </Card>
      </div>

      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Activity className="h-4 w-4" />
        监控详情请在左侧「系统监控」分区查看
      </div>
    </div>
  )
}
