'use client'

import { useQuery } from '@tanstack/react-query'
import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'

export default function DomainsPage() {
  const { data: domains, isLoading } = useQuery({
    queryKey: ['domains'],
    queryFn: async () => {
      const response = await fetch('http://localhost:8000/api/v1/domains/')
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
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-3xl font-bold">领域管理</h1>
          <p className="text-muted-foreground">管理和配置资讯领域</p>
        </div>
        <Button>创建新领域</Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {domains?.items?.map((domain: any) => (
          <Link key={domain.id} href={`/domains/${domain.id}`}>
            <Card className="hover:shadow-lg transition-shadow cursor-pointer h-full">
              <CardHeader>
                <div className="flex justify-between items-start">
                  <CardTitle className="text-lg">{domain.name}</CardTitle>
                  <Badge variant={domain.status === 'active' ? 'default' : 'secondary'}>
                    {domain.status === 'active' ? '活跃' : '暂停'}
                  </Badge>
                </div>
                <CardDescription className="mt-2">
                  {domain.description || '暂无描述'}
                </CardDescription>
              </CardHeader>
              <CardContent>
                <div className="space-y-2 text-sm text-muted-foreground">
                  <div className="flex justify-between">
                    <span>关键词数量:</span>
                    <span>{domain.keywords?.length || 0}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>创建时间:</span>
                    <span>{new Date(domain.created_at).toLocaleDateString('zh-CN')}</span>
                  </div>
                </div>
              </CardContent>
            </Card>
          </Link>
        ))}
      </div>

      {domains?.items?.length === 0 && (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-4">暂无领域</p>
            <Button>创建第一个领域</Button>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
