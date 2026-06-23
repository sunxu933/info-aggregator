'use client'

import { useParams, useRouter } from 'next/navigation'
import { useQuery } from '@tanstack/react-query'
import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { ArrowLeft, RefreshCw } from 'lucide-react'

export default function DomainDetailPage() {
  const params = useParams()
  const router = useRouter()
  const domainId = params.id as string

  const { data: domain, isLoading, refetch } = useQuery({
    queryKey: ['domain', domainId],
    queryFn: async () => {
      const response = await fetch(`http://localhost:8000/api/v1/domains/${domainId}`)
      if (!response.ok) throw new Error('Failed to fetch domain')
      return response.json()
    }
  })

  const { data: sources } = useQuery({
    queryKey: ['sources', domainId],
    queryFn: async () => {
      const response = await fetch(`http://localhost:8000/api/v1/sources/?domain_id=${domainId}`)
      return response.json()
    }
  })

  const { data: top20 } = useQuery({
    queryKey: ['top20', domainId],
    queryFn: async () => {
      const response = await fetch(`http://localhost:8000/api/v1/articles/top20/${domainId}`)
      return response.json()
    }
  })

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-muted-foreground">加载中...</div>
      </div>
    )
  }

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
        <Button onClick={() => refetch()} variant="outline">
          <RefreshCw className="h-4 w-4 mr-2" />
          刷新
        </Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">关键词</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="flex flex-wrap gap-2">
              {domain?.keywords?.map((keyword: string, index: number) => (
                <Badge key={index} variant="secondary">{keyword}</Badge>
              ))}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">状态</CardTitle>
          </CardHeader>
          <CardContent>
            <Badge variant={domain?.status === 'active' ? 'default' : 'secondary'}>
              {domain?.status === 'active' ? '活跃' : '暂停'}
            </Badge>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">信源数量</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{sources?.items?.length || 0}</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-medium">今日Top20</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-2xl font-bold">{top20?.items?.length || 0}</p>
          </CardContent>
        </Card>
      </div>

      <Tabs defaultValue="top20">
        <TabsList>
          <TabsTrigger value="top20">今日Top20</TabsTrigger>
          <TabsTrigger value="sources">信源</TabsTrigger>
          <TabsTrigger value="articles">所有文章</TabsTrigger>
          <TabsTrigger value="settings">设置</TabsTrigger>
        </TabsList>

        <TabsContent value="top20" className="space-y-4">
          {top20?.items?.length === 0 ? (
            <Card>
              <CardContent className="py-12 text-center">
                <p className="text-muted-foreground">暂无Top20文章</p>
                <p className="text-sm text-muted-foreground mt-2">
                  等待文章采集和评分完成
                </p>
              </CardContent>
            </Card>
          ) : (
            <div className="space-y-3">
              {top20?.items?.map((article: any, index: number) => (
                <Card key={article.id}>
                  <CardContent className="py-4">
                    <div className="flex gap-4">
                      <div className="text-2xl font-bold text-muted-foreground w-8 flex-shrink-0">
                        {index + 1}
                      </div>
                      <div className="flex-1 min-w-0">
                        <a
                          href={article.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="font-medium hover:text-primary transition-colors line-clamp-2"
                        >
                          {article.title}
                        </a>
                        <div className="flex items-center gap-4 mt-2 text-sm text-muted-foreground">
                          <span>来源: {article.source_name || '未知'}</span>
                          <span>评分: {article.final_score?.toFixed(2)}</span>
                          {article.published_at && (
                            <span>{new Date(article.published_at).toLocaleDateString('zh-CN')}</span>
                          )}
                        </div>
                      </div>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </TabsContent>

        <TabsContent value="sources" className="space-y-4">
          {sources?.items?.map((source: any) => (
            <Card key={source.id}>
              <CardHeader>
                <div className="flex justify-between items-start">
                  <div>
                    <CardTitle className="text-lg">{source.name}</CardTitle>
                    <CardDescription>
                      <a href={source.url} target="_blank" rel="noopener noreferrer" className="hover:underline">
                        {source.url}
                      </a>
                    </CardDescription>
                  </div>
                  <Badge variant={source.status === 'active' ? 'default' : 'secondary'}>
                    {source.status}
                  </Badge>
                </div>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
                  <div>
                    <span className="text-muted-foreground">类型:</span>
                    <span className="ml-2">{source.source_type}</span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">质量分数:</span>
                    <span className="ml-2">{source.quality_score?.toFixed(2) || 'N/A'}</span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">最后采集:</span>
                    <span className="ml-2">
                      {source.last_fetched_at
                        ? new Date(source.last_fetched_at).toLocaleDateString('zh-CN')
                        : '从未'}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">状态:</span>
                    <span className="ml-2">{source.status}</span>
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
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
