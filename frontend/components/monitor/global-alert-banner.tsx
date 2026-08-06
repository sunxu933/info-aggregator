'use client'

import { useQuery } from '@tanstack/react-query'
import Link from 'next/link'
import { AlertTriangle, XCircle, ChevronRight } from 'lucide-react'
import apiClient from '@/lib/api'
import { cn } from '@/lib/utils'
import { usePathname } from 'next/navigation'

/**
 * Global alert banner shown at the top of every authenticated page when there
 * are active monitoring alerts. Polls /monitor/status every 60s.
 */
export function GlobalAlertBanner() {
  const pathname = usePathname()

  const { data } = useQuery({
    queryKey: ['monitor-banner'],
    queryFn: () => apiClient.monitor.getStatus(),
    refetchInterval: 60000,
    // don't retry aggressively — a down backend shouldn't spam
    retry: 1,
  })

  // Hide on login/register and inside settings (monitor section has its own UI).
  if (pathname === '/login' || pathname === '/register' || pathname.startsWith('/settings')) {
    return null
  }

  const alerts = data?.active_alerts || []
  if (alerts.length === 0) return null

  const hasCritical = alerts.some((a: any) => a.severity === 'critical')
  const bg = hasCritical ? 'bg-red-600' : 'bg-yellow-500'
  const Icon = hasCritical ? XCircle : AlertTriangle

  return (
    <Link
      href="/settings?tab=monitor"
      className={cn(
        'block w-full text-white text-sm px-4 py-2 flex items-center justify-center gap-2 hover:opacity-90 transition-opacity',
        bg
      )}
    >
      <Icon className="h-4 w-4 flex-shrink-0" />
      <span>
        系统告警：{hasCritical
          ? `${alerts.filter((a: any) => a.severity === 'critical').length} 项严重故障`
          : `${alerts.length} 项告警`} · {alerts[0]?.message?.slice(0, 50)}
      </span>
      <ChevronRight className="h-4 w-4 flex-shrink-0" />
      <span className="underline">查看详情</span>
    </Link>
  )
}
