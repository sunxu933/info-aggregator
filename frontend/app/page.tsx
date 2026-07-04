'use client'

import { useQuery } from '@tanstack/react-query'
import Link from 'next/link'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DomainCard } from '@/components/domain-card'
import { ArticleCard } from '@/components/article-card'
import apiClient from '@/lib/api'
import { Globe, Newspaper, Activity, Database, ArrowRight } from 'lucide-react'

export default function Home() {
  const { data: overview, isLoading: overviewLoading, error: overviewError } = useQuery({
    queryKey: ['overview'],
    queryFn: () => apiClient.analytics.getOverview(),
  })

  const { data: domains, isLoading: domainsLoading, isError: domainsIsError, error: domainsError } = useQuery({
    queryKey: ['domains-home'],
    queryFn: () => apiClient.domains.list({ limit: 6 }),
  })

  const { data: top20Data, isLoading: top20Loading } = useQuery({
    queryKey: ['home-top20'],
    queryFn: () => {
      if (domains?.items?.length > 0) {
        // 使用最近有数据的日期，或者不传日期（后端会返回最近的文章）
        return apiClient.articles.getTop20(domains.items[0].id)
      }
      return null
    },
    enabled: !!domains?.items?.length,
  })

  const statCards = [
    {
      title: '领域数',
      value: overview?.stats?.total_domains ?? '-',
      icon: Globe,
      color: 'text-blue-600',
    },
    {
      title: '活跃信源',
      value: overview?.stats?.total_sources ?? '-',
      icon: Database,
      color: 'text-green-600',
    },
    {
      title: '今日文章',
      value: overview?.stats?.articles_last_24h ?? '-',
      icon: Newspaper,
      color: 'text-orange-600',
    },
    {
      title: '系统状态',
      value: overviewError ? '异常' : '正常',
      icon: Activity,
      color: overviewError ? 'text-red-600' : 'text-emerald-600',
    },
  ]

  return (
    <div className="space-y-8">
      {/* 概览统计卡片 */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {statCards.map((stat) => (
          <Card key={stat.title}>
            <CardHeader className="flex flex-row items-center justify-between pb-2">
              <CardTitle className="text-sm font-medium text-muted-foreground">
                {stat.title}
              </CardTitle>
              <stat.icon className={`h-4 w-4 ${stat.color}`} />
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">{overviewLoading ? '...' : stat.value}</div>
            </CardContent>
          </Card>
        ))}
      </div>

      {/* 领域快速入口 */}
      <div>
        <div className="flex justify-between items-center mb-4">
          <h2 className="text-xl font-semibold">领域概览</h2>
          <Link href="/domains">
            <Button variant="outline" size="sm">
              查看全部 <ArrowRight className="h-4 w-4 ml-1" />
            </Button>
          </Link>
        </div>
        {domainsLoading ? (
          <div className="text-muted-foreground py-8 text-center">加载中...</div>
        ) : domainsIsError ? (
          <Card>
            <CardContent className="py-8 text-center">
              <p className="text-red-500 mb-2">加载领域数据失败</p>
              <p className="text-sm text-muted-foreground">{domainsError.message}</p>
            </CardContent>
          </Card>
        ) : !domains?.items?.length ? (
          <Card>
            <CardContent className="py-8 text-center">
              <p className="text-muted-foreground mb-2">暂无领域</p>
              <Link href="/domains">
                <Button size="sm">创建第一个领域</Button>
              </Link>
            </CardContent>
          </Card>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {domains.items.map((domain: any) => (
              <DomainCard key={domain.id} domain={domain} />
            ))}
          </div>
        )}
      </div>

      {/* 今日Top20 概览 */}
      <div>
        <div className="flex justify-between items-center mb-4">
          <h2 className="text-xl font-semibold">今日 Top20 概览</h2>
          {domains?.items?.length > 0 && (
            <Link href={`/articles/daily`}>
              <Button variant="outline" size="sm">
                查看完整列表 <ArrowRight className="h-4 w-4 ml-1" />
              </Button>
            </Link>
          )}
        </div>
        {top20Loading ? (
          <div className="text-muted-foreground py-8 text-center">加载中...</div>
        ) : !top20Data?.items?.length ? (
          <Card>
            <CardContent className="py-8 text-center">
              <p className="text-muted-foreground mb-2">暂无 Top20 文章</p>
              <p className="text-sm text-muted-foreground">等待文章采集和评分完成</p>
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-3">
            {top20Data.items.slice(0, 5).map((article: any, index: number) => (
              <ArticleCard
                key={article.article_id || article.id}
                article={{ ...article, daily_rank: index + 1 }}
                showRank={true}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
