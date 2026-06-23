'use client'

import { useQuery } from '@tanstack/react-query'
import Link from 'next/link'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import apiClient from '@/lib/api'
import { Activity, Database, Globe, Newspaper } from 'lucide-react'

export default function DashboardPage() {
  const { data: overview, isLoading, isError, error } = useQuery({
    queryKey: ['overview'],
    queryFn: () => apiClient.analytics.getOverview(),
  })

  const stats = [
    {
      title: '总领域数',
      value: overview?.total_domains ?? '-',
      icon: Globe,
      description: '已配置的资讯领域'
    },
    {
      title: '活跃信源',
      value: overview?.total_sources ?? '-',
      icon: Database,
      description: '正在采集的信源'
    },
    {
      title: '今日文章',
      value: overview?.today_articles ?? '-',
      icon: Newspaper,
      description: '今日采集的文章数'
    },
    {
      title: '运行状态',
      value: isError ? '异常' : '正常',
      icon: Activity,
      description: isError ? error?.message : '系统运行正常'
    }
  ]

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">仪表板</h1>
        <p className="text-muted-foreground">系统概览和运行状态</p>
      </div>

      {isError && (
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">⚠️ 后端连接异常</p>
            <p className="text-sm text-red-500 mt-1">{error?.message}</p>
            <p className="text-sm text-muted-foreground mt-2">
              请确认后端服务已启动 (http://localhost:8000)
            </p>
          </CardContent>
        </Card>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {stats.map((stat) => (
          <Card key={stat.title}>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                {stat.title}
              </CardTitle>
              <stat.icon className="h-4 w-4 text-muted-foreground" />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">{isLoading ? '...' : stat.value}</div>
              <p className="text-xs text-muted-foreground mt-1">{stat.description}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <CardTitle>快速操作</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <Link href="/domains" className="block p-3 rounded-lg hover:bg-accent transition-colors">
              <div className="font-medium">管理领域</div>
              <div className="text-sm text-muted-foreground">查看和配置资讯领域</div>
            </Link>
            <Link href="/articles/daily" className="block p-3 rounded-lg hover:bg-accent transition-colors">
              <div className="font-medium">每日Top20</div>
              <div className="text-sm text-muted-foreground">查看今日精选文章</div>
            </Link>
            <a href={`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'}/../docs`} target="_blank" className="block p-3 rounded-lg hover:bg-accent transition-colors">
              <div className="font-medium">API文档</div>
              <div className="text-sm text-muted-foreground">查看后端API文档</div>
            </a>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>系统信息</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-sm">
            <div className="flex justify-between">
              <span className="text-muted-foreground">版本:</span>
              <span>1.0.0</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">后端API:</span>
              <span>{process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">数据库:</span>
              <span>PostgreSQL + pgvector</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">缓存:</span>
              <span>Redis</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">嵌入模型:</span>
              <span>Jina AI v2</span>
            </div>
            <div className="flex justify-between">
              <span className="text-muted-foreground">评分模型:</span>
              <span>DeepSeek v4</span>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
