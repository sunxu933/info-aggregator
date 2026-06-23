'use client'

import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Top20List } from '@/components/top20-list'
import apiClient from '@/lib/api'
import { ArrowLeft, Calendar } from 'lucide-react'

export default function DailyTop20Page() {
  const searchParams = useSearchParams()
  const domainIdParam = searchParams.get('domainId')
  const date = searchParams.get('date') || new Date().toISOString().split('T')[0]

  // 先加载领域列表，获取默认 domainId
  const { data: domains, isLoading: domainsLoading, isError: domainsError, error: domainsErr } = useQuery({
    queryKey: ['domains-daily'],
    queryFn: () => apiClient.domains.list({ limit: 10, status: 'active' }),
  })

  // 确定当前 domainId：优先使用 URL 参数，否则取第一个活跃领域
  const domainId = domainIdParam
    ? parseInt(domainIdParam)
    : domains?.items?.length > 0
      ? domains.items[0].id
      : null

  const currentDomain = domains?.items?.find((d: any) => d.id === domainId)

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link href="/domains">
            <Button variant="ghost" size="icon">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <h1 className="text-3xl font-bold">每日Top20文章</h1>
            <div className="flex items-center gap-2 text-muted-foreground">
              <Calendar className="h-4 w-4" />
              <span>{date}</span>
              {currentDomain && (
                <span>· {currentDomain.name}</span>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* 领域选择器 */}
      {domains?.items?.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {domains.items.map((domain: any) => (
            <Link key={domain.id} href={`/articles/daily?domainId=${domain.id}&date=${date}`}>
              <Button
                variant={domain.id === domainId ? 'default' : 'outline'}
                size="sm"
              >
                {domain.name}
              </Button>
            </Link>
          ))}
        </div>
      )}

      {/* 加载领域列表失败 */}
      {domainsError && (
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">加载领域数据失败</p>
            <p className="text-sm text-red-500 mt-1">{domainsErr?.message}</p>
          </CardContent>
        </Card>
      )}

      {/* 没有活跃领域 */}
      {!domainsLoading && !domainsError && !domains?.items?.length && (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-2">暂无活跃领域</p>
            <Link href="/domains">
              <Button size="sm">创建领域</Button>
            </Link>
          </CardContent>
        </Card>
      )}

      {/* Top20 列表 */}
      {domainId && (
        <Top20List domainId={domainId} date={date} />
      )}
    </div>
  )
}
