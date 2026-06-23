'use client'

import { useParams } from 'next/navigation'
import { useQuery } from '@tanstack/react-query'
import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { Top20List } from '@/components/top20-list'
import { SourceList } from '@/components/source-list'
import apiClient from '@/lib/api'
import { ArrowLeft, RefreshCw } from 'lucide-react'

export default function DomainDetailPage() {
  const params = useParams()
  const domainId = parseInt(params.id as string)

  const { data: domain, isLoading: domainLoading, isError: domainError, error: domainErr, refetch: refetchDomain } = useQuery({
    queryKey: ['domain', domainId],
    queryFn: () => apiClient.domains.get(domainId),
    enabled: !!domainId
  })

  const { data: domainStats } = useQuery({
    queryKey: ['domain-stats', domainId],
    queryFn: () => apiClient.domains.getStats(domainId),
    enabled: !!domainId
  })

  if (domainLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-muted-foreground">加载中...</div>
      </div>
    )
  }

  if (domainError) {
    return (
      <div className="space-y-6">
        <Link href="/domains">
          <Button variant="ghost" size="icon">
            <ArrowLeft className="h-4 w-4" />
          </Button>
        </Link>
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">加载领域详情失败</p>
            <p className="text-sm text-red-500 mt-1">{domainErr?.message}</p>
            <Button variant="outline" size="sm" onClick={() => refetchDomain()} className="mt-4">
              重试
            </Button>
          </CardContent>
        </Card>
      </div>
    )
  }

  const overviewCards = [
    {
      title: '关键词',
      content: (
        <div className="flex flex-wrap gap-2">
          {domain?.keywords?.map((keyword: string, index: number) => (
            <Badge key={index} variant="secondary">{keyword}</Badge>
          ))}
        </div>
      )
    },
    {
      title: '状态',
      content: (
        <Badge variant={domain?.status === 'active' ? 'default' : 'secondary'}>
          {domain?.status === 'active' ? '活跃' : '暂停'}
        </Badge>
      )
    },
    {
      title: '信源数量',
      content: (
        <p className="text-2xl font-bold">{domainStats?.total_sources ?? '-'}</p>
      )
    },
    {
      title: '今日Top20',
      content: (
        <p className="text-2xl font-bold">{domainStats?.today_top20_count ?? '-'}</p>
      )
    },
  ]

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-4">
        <Link href="/domains">
          <Button variant="ghost" size="icon">
            <ArrowLeft className="h-4 w-4" />
          </Button>
        </Link>
        <div className="flex-1">
          <h1 className="text-3xl font-bold">{domain?.name}</h1>
          <p className="text-muted-foreground">{domain?.description}</p>
        </div>
        <Button onClick={() => refetchDomain()} variant="outline">
          <RefreshCw className="h-4 w-4 mr-2" />
          刷新
        </Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        {overviewCards.map((card) => (
          <Card key={card.title}>
            <CardHeader>
              <CardTitle className="text-sm font-medium">{card.title}</CardTitle>
            </CardHeader>
            <CardContent>{card.content}</CardContent>
          </Card>
        ))}
      </div>

      <Tabs defaultValue="top20">
        <TabsList>
          <TabsTrigger value="top20">今日Top20</TabsTrigger>
          <TabsTrigger value="sources">信源</TabsTrigger>
          <TabsTrigger value="articles">所有文章</TabsTrigger>
          <TabsTrigger value="settings">设置</TabsTrigger>
        </TabsList>

        <TabsContent value="top20">
          <Top20List domainId={domainId} />
        </TabsContent>

        <TabsContent value="sources">
          <SourceList domainId={domainId} />
        </TabsContent>

        <TabsContent value="articles">
          <Card>
            <CardContent className="py-12 text-center">
              <p className="text-muted-foreground">文章列表功能开发中</p>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="settings">
          <Card>
            <CardContent className="py-12 text-center">
              <p className="text-muted-foreground">设置功能开发中</p>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  )
}
