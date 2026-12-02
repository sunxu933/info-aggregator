'use client'

import * as React from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'

import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { useToast } from '@/components/ui/use-toast'
import apiClient, { apiErrorMessage } from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import { trackInterest } from '@/lib/track'

interface Suggestion {
  name: string
  description: string
  keywords: Record<string, number>
  rationale: string
}

const REC_CACHE_KEY = 'interest-recs-cache'
const REC_CACHE_TTL_MS = 6 * 60 * 60 * 1000

function readRecCache(): { suggestions?: Suggestion[]; signal_count?: number; reason?: string } | undefined {
  if (typeof window === 'undefined') return undefined
  try {
    const raw = sessionStorage.getItem(REC_CACHE_KEY)
    if (!raw) return undefined
    const parsed = JSON.parse(raw) as { at?: number; data?: { suggestions?: Suggestion[]; signal_count?: number; reason?: string } }
    if (!parsed.at || Date.now() - parsed.at > REC_CACHE_TTL_MS || !parsed.data) return undefined
    return parsed.data
  } catch {
    return undefined
  }
}

function writeRecCache(data: unknown) {
  try {
    sessionStorage.setItem(REC_CACHE_KEY, JSON.stringify({ at: Date.now(), data }))
  } catch {
    /* 隐私模式或配额满时跳过缓存 */
  }
}

/**
 * "猜你想关注" — 基于无感行为画像(点击/搜索/反馈)的 LLM 新领域推荐。
 * 用户点"一键创建"后, 后端自动完成建域 + 信源发现 + 进入采集评分流水线。
 */
export function InterestRecs() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const readOnly = useAuth().user?.role === 'demo'
  const [localDismissed, setLocalDismissed] = React.useState<string[]>([])
  const [fetchEnabled, setFetchEnabled] = React.useState(false)

  React.useEffect(() => {
    const cached = readRecCache()
    if (cached) {
      queryClient.setQueryData(['interest-recs'], cached)
      return
    }
    const timer = window.setTimeout(() => setFetchEnabled(true), 1500)
    return () => window.clearTimeout(timer)
  }, [queryClient])

  const { data, isLoading } = useQuery({
    queryKey: ['interest-recs'],
    queryFn: async () => {
      const result = await apiClient.interests.recommendations()
      writeRecCache(result)
      return result
    },
    enabled: fetchEnabled,
    staleTime: REC_CACHE_TTL_MS,
    refetchOnWindowFocus: false,
    retry: false,
  })

  const suggestions: Suggestion[] = React.useMemo(() => {
    const raw: Suggestion[] = data?.suggestions ?? []
    return raw.filter((s) => !localDismissed.includes(s.name))
  }, [data, localDismissed])

  const [accepting, setAccepting] = React.useState<string | null>(null)

  async function handleAccept(s: Suggestion) {
    setAccepting(s.name)
    try {
      const res = await apiClient.interests.accept({
        name: s.name,
        description: s.description,
        keywords: s.keywords,
      })
      toast({
        title: `已创建领域「${res.domain_name}」`,
        description: res.message,
        duration: 6000,
      })
      setLocalDismissed((prev) => [...prev, s.name])
      // 新域进入领域列表
      void queryClient.invalidateQueries({ queryKey: ['home-domains'] })
      void queryClient.invalidateQueries({ queryKey: ['domains-daily'] })
    } catch (err: any) {
      toast({
        title: '创建失败',
        description: apiErrorMessage(err),
        variant: 'destructive',
      })
    } finally {
      setAccepting(null)
    }
  }

  function handleDismiss(s: Suggestion) {
    trackInterest('rec_dismissed', {
      detail: { name: s.name },
      dedupeKey: `rec-dismissed:${s.name}`,
    })
    setLocalDismissed((prev) => [...prev, s.name])
  }

  if (isLoading) return null

  const signalCount = data?.signal_count ?? 0
  // 有行为信号就一直展示卡片: 有推荐给推荐, 没推荐给原因 —— 让功能
  // "看得见"而不是空推荐时凭空消失 (用户会误以为坏了)。信号为零才隐藏。
  if (signalCount === 0) return null

  return (
    <Card>
      <CardContent className="p-5">
        <div className="mb-3 flex items-center gap-1.5">
          <Sparkles className="h-4 w-4 text-primary" />
          <h3 className="font-semibold">猜你想关注</h3>
          <Badge variant="outline" className="ml-auto text-[10px]">
            基于你的浏览行为
          </Badge>
        </div>
        {!suggestions.length && (
          <p className="mb-2 text-xs text-muted-foreground">
            {data?.reason || '暂无新领域推荐 — 你的关注方向已有对应领域覆盖'}
            （已记录 {signalCount} 条行为信号，继续浏览会更新画像）
          </p>
        )}
        <div className="space-y-3">
          {suggestions.map((s) => (
            <div
              key={s.name}
              className="rounded-md border border-dashed p-3 text-sm"
            >
              <div className="font-medium">{s.name}</div>
              {s.description && (
                <p className="mt-1 text-xs text-muted-foreground">{s.description}</p>
              )}
              {s.rationale && (
                <p className="mt-1 text-xs text-muted-foreground/80">
                  依据: {s.rationale}
                </p>
              )}
              <div className="mt-2 flex gap-2">
                <Button
                  size="sm"
                  className="h-7 text-xs"
                  disabled={readOnly || accepting === s.name}
                  title={readOnly ? '只读账号不能创建领域' : undefined}
                  onClick={() => void handleAccept(s)}
                >
                  {accepting === s.name ? '创建中...' : '一键创建'}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 text-xs text-muted-foreground"
                  onClick={() => handleDismiss(s)}
                >
                  不感兴趣
                </Button>
              </div>
            </div>
          ))}
        </div>
        {suggestions.length > 0 && (
          <p className="mt-3 text-[10px] text-muted-foreground/70">
            创建后系统自动发现并验证信源, 文章将在采集评分后陆续出现。
          </p>
        )}
      </CardContent>
    </Card>
  )
}
