'use client'

import { useQuery } from '@tanstack/react-query'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { DomainCard } from '@/components/domain-card'
import apiClient from '@/lib/api'

export default function DomainsPage() {
  const { data: domains, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['domains'],
    queryFn: () => apiClient.domains.list(),
  })

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-muted-foreground">加载中...</div>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="space-y-6">
        <div className="flex justify-between items-center">
          <div>
            <h1 className="text-3xl font-bold">领域管理</h1>
            <p className="text-muted-foreground">管理和配置资讯领域</p>
          </div>
        </div>
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">加载领域数据失败</p>
            <p className="text-sm text-red-500 mt-1">{error?.message}</p>
            <Button variant="outline" size="sm" onClick={() => refetch()} className="mt-4">
              重试
            </Button>
          </CardContent>
        </Card>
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
        <Button disabled>创建新领域</Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {domains?.items?.map((domain: any) => (
          <DomainCard key={domain.id} domain={domain} />
        ))}
      </div>

      {domains?.items?.length === 0 && (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-4">暂无领域</p>
            <Button disabled>创建第一个领域</Button>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
