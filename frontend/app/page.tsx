'use client'

import { Suspense } from 'react'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { useQuery } from '@tanstack/react-query'
import { Card, CardContent } from '@/components/ui/card'
import { ContentFeed } from '@/components/content-feed'
import { DomainFilter } from '@/components/domain-filter'
import { InterestRecs } from '@/components/interest-recs'
import { PageTitle } from '@/components/page-title'
import apiClient from '@/lib/api'
import { trackInterest } from '@/lib/track'
import { markArticleVisited } from '@/lib/visited'
import { TrendingUp } from 'lucide-react'

function Top20Sidebar({ domainId }: { domainId: number | null }) {
  const { data: top20 } = useQuery({
    queryKey: ['home-top20', domainId],
    queryFn: () => {
      if (domainId) {
        return apiClient.articles.getTop20(domainId)
      }
      return apiClient.articles.getTop20()
    },
  })

  const items = top20?.items ?? []

  return (
    <Card>
      <CardContent className="p-5">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="font-semibold">今日 Top20</h3>
          <Link href="/articles/daily" className="text-xs text-primary hover:underline">
            完整列表 →
          </Link>
        </div>
        {items.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">暂无 Top20 文章</p>
        ) : (
          <ol className="space-y-3">
            {items.slice(0, 5).map((article: any, index: number) => (
              <li key={article.article_id ?? article.id} className="flex gap-2.5">
                <span
                  className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                    index < 3 ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground'
                  }`}
                >
                  {index + 1}
                </span>
                <div className="min-w-0">
                  <Link
                    href={`/articles/${article.article_id ?? article.id}`}
                    onClick={() => {
                      const id = article.article_id ?? article.id
                      if (id != null) {
                        trackInterest('article_click', { articleId: Number(id) })
                        markArticleVisited(Number(id))
                      }
                    }}
                    className="line-clamp-2 text-sm font-medium hover:text-primary"
                  >
                    {article.title}
                  </Link>
                  <div className="mt-0.5 text-xs text-muted-foreground">
                    {article.source_name ?? '未知来源'}
                    {(article.final_score ?? article.final_rank_score) != null && (
                      <span className="ml-1 text-green-600">
                        {(article.final_score ?? article.final_rank_score).toFixed(2)}
                      </span>
                    )}
                  </div>
                </div>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  )
}

function TrendingSidebar({ domainId }: { domainId: number | null }) {
  const { data: trending } = useQuery({
    queryKey: ['home-trending', domainId],
    queryFn: () =>
      apiClient.content.getTrending({
        ...(domainId ? { domain_id: domainId } : {}),
        hours: 24,
        limit: 10,
      }),
  })

  const items = trending?.items ?? []

  return (
    <Card>
      <CardContent className="p-5">
        <div className="mb-3 flex items-center gap-2 font-semibold">
          <TrendingUp className="h-4 w-4 text-primary" />
          24小时趋势
        </div>
        {items.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">暂无趋势数据</p>
        ) : (
          <ol className="space-y-2.5">
            {items.slice(0, 5).map((article: any) => (
              <li key={article.id ?? article.article_id}>
                <Link
                  href={`/articles/${article.article_id ?? article.id}`}
                  onClick={() => {
                    const id = article.article_id ?? article.id
                    if (id != null) {
                      trackInterest('article_click', { articleId: Number(id) })
                      markArticleVisited(Number(id))
                    }
                  }}
                  className="line-clamp-2 text-sm hover:text-primary"
                >
                  {article.title}
                </Link>
                <div className="text-xs text-muted-foreground">
                  {article.source_name ?? '未知来源'}
                </div>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  )
}

function HomeInner() {
  const router = useRouter()
  const searchParams = useSearchParams()
  // 选中领域进地址栏 (?domain=): 刷新/分享/后退不再丢 —— 与搜索/新政页同口径
  const domainParam = searchParams.get('domain')
  const parsed = domainParam ? parseInt(domainParam, 10) : NaN
  const domainId = Number.isFinite(parsed) && parsed > 0 ? parsed : null

  function setDomain(id: number | null) {
    router.replace(id == null ? '/' : `/?domain=${id}`)
  }

  const { data: domains } = useQuery({
    queryKey: ['home-domains'],
    // status=active: 归档域不出现在领域 chips (设置页保留全量)
    queryFn: () => apiClient.domains.list({ limit: 50, status: 'active' }),
  })

  return (
    <div className="space-y-6">
      <PageTitle title="内容流" />
      <div className="flex flex-col gap-4 md:flex-row">
        <div className="min-w-0 flex-1">
          <div className="mb-4">
            <h1 className="text-2xl font-bold">内容流</h1>
            <p className="text-sm text-muted-foreground">为你精选的高质量信息，最新发布优先</p>
          </div>
          <div className="mb-4">
            <DomainFilter
              domains={(domains?.items ?? []).map((d: any) => ({ id: d.id, name: d.name }))}
              value={domainId}
              onChange={setDomain}
            />
          </div>
          <ContentFeed domainId={domainId} resetKey={domainId == null ? 'all' : `d${domainId}`} />
        </div>

        <aside className="w-full shrink-0 space-y-4 md:w-80">
          <Top20Sidebar domainId={domainId} />
          <TrendingSidebar domainId={domainId} />
          <InterestRecs />
        </aside>
      </div>
    </div>
  )
}

export default function Home() {
  // useSearchParams 需要 Suspense 边界 (Next 14 对静态预渲染页面的要求)
  return (
    <Suspense fallback={<div className="py-20 text-center text-muted-foreground">加载中...</div>}>
      <HomeInner />
    </Suspense>
  )
}
