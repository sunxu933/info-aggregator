'use client'

import { Suspense } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Top20List } from '@/components/top20-list'
import { DateSwitcher } from '@/components/date-switcher'
import { DomainFilter } from '@/components/domain-filter'
import apiClient from '@/lib/api'
import { PageTitle } from '@/components/page-title'
import { ArrowLeft, Calendar } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { todayLocal } from '@/lib/time'

function DailyTop20Inner() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const domainIdParam = searchParams.get('domainId')
  const date = searchParams.get('date') || todayLocal()

  const { data: domains } = useQuery({
    queryKey: ['domains-daily'],
    queryFn: () => apiClient.domains.list({ limit: 100, status: 'active' }),
  })

  // null = 全部领域。默认即全部 —— 此前无参数时强制回落到第一个域,
  // 导致「全部领域」按钮点了像没点(URL 变了、列表还是第一域)。
  const domainId = domainIdParam ? parseInt(domainIdParam) : null
  const currentDomain = domains?.items?.find((d: any) => d.id === domainId)

  function navigate(domainIdValue: number | null, dateValue: string) {
    const params = new URLSearchParams()
    if (domainIdValue != null) params.set('domainId', String(domainIdValue))
    if (dateValue) params.set('date', dateValue)
    router.push(`/articles/daily${params.toString() ? `?${params.toString()}` : ''}`)
  }

  return (
    <div className="space-y-6">
      <PageTitle title="每日Top20" />
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Link href="/">
            <Button variant="ghost" size="icon" aria-label="返回内容流">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <h1 className="text-2xl font-bold">每日Top20文章</h1>
            <div className="flex items-center gap-2 text-muted-foreground text-sm">
              <Calendar className="h-4 w-4" />
              <span>截止 {date}</span>
              {currentDomain && <span>· {currentDomain.name}</span>}
            </div>
            <p className="text-xs text-muted-foreground">
              日期是榜单截止日。没有当天快照时，包含截止日及之前 7 天内入选的文章。
            </p>
          </div>
        </div>
        <DateSwitcher value={date} onChange={(d) => navigate(domainId, d)} />
      </div>

      {domains?.items?.length > 0 && (
        <DomainFilter
          domains={(domains.items as any[]).map((d: any) => ({ id: d.id, name: d.name }))}
          value={domainId}
          onChange={(id) => navigate(id, date)}
        />
      )}

      {/* 仅当查询已返回且确为空时才提示; domains 未返回时这里是 false,
          避免"暂无活跃领域"在加载期间先闪一下再被替换掉 */}
      {domains?.items?.length === 0 && (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-2">暂无活跃领域</p>
            <Link href="/settings?tab=domains">
              <Button size="sm">创建领域</Button>
            </Link>
          </CardContent>
        </Card>
      )}

      <Top20List domainId={domainId} date={date} />
    </div>
  )
}

export default function DailyTop20Page() {
  return (
    <Suspense fallback={<div className="py-20 text-center text-muted-foreground">加载中...</div>}>
      <DailyTop20Inner />
    </Suspense>
  )
}
