'use client'

import { useEffect } from 'react'
import { useParams } from 'next/navigation'
import Link from 'next/link'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ContentFeed } from '@/components/content-feed'
import { Top20List } from '@/components/top20-list'
import apiClient from '@/lib/api'
import { ArrowLeft, Settings } from 'lucide-react'

export default function DomainDetailPage() {
  const params = useParams()
  const domainId = parseInt(params.id as string)

  const { data: domain, isLoading, isError } = useQuery({
    queryKey: ['domain', domainId],
    queryFn: () => apiClient.domains.get(domainId),
    enabled: !!domainId,
  })

  // 动态页标题: 领域名
  useEffect(() => {
    if (domain) {
      document.title = `${domain.name} · IA秒知零一`
    }
  }, [domain])

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64 text-muted-foreground">
        加载中...
      </div>
    )
  }

  if (isError || !domain) {
    return (
      <div className="space-y-6">
        <Link href="/">
          <Button variant="ghost" size="icon" aria-label="返回">
            <ArrowLeft className="h-4 w-4" />
          </Button>
        </Link>
        <div className="py-12 text-center text-muted-foreground">加载领域详情失败</div>
      </div>
    )
  }

  const keywords: string[] = Array.isArray(domain.keywords)
    ? domain.keywords
    : domain.keywords && typeof domain.keywords === 'object'
      ? Object.keys(domain.keywords)
      : []

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-4">
        <Link href="/">
          <Button variant="ghost" size="icon" aria-label="返回内容流">
            <ArrowLeft className="h-4 w-4" />
          </Button>
        </Link>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold">{domain.name}</h1>
            <Badge variant={domain.status === 'active' ? 'default' : 'secondary'}>
              {domain.status === 'active' ? '活跃' : '暂停'}
            </Badge>
          </div>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {keywords.slice(0, 8).map((kw) => (
              <Badge key={kw} variant="secondary" className="text-xs">
                {kw}
              </Badge>
            ))}
          </div>
        </div>
        <Button asChild variant="outline">
          <Link href={`/settings?tab=sources&domain_id=${domainId}`}>
            <Settings className="mr-1 h-4 w-4" />
            管理此领域
          </Link>
        </Button>
      </div>

      <Tabs defaultValue="feed">
        <TabsList>
          <TabsTrigger value="feed">内容流</TabsTrigger>
          <TabsTrigger value="top20">近期Top20</TabsTrigger>
        </TabsList>
        <TabsContent value="feed">
          {/* 不传 minScore: 与首页内容流一致, 走服务端的域内相对门槛 */}
          <ContentFeed domainId={domainId} showTop20Toggle={false} />
        </TabsContent>
        <TabsContent value="top20">
          <Top20List domainId={domainId} />
        </TabsContent>
      </Tabs>
    </div>
  )
}
