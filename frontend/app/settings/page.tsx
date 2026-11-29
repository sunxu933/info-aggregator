'use client'

import { Suspense } from 'react'
import { useSearchParams } from 'next/navigation'
import { PageTitle } from '@/components/page-title'
import { SettingsLayout, SETTINGS_SECTIONS } from '@/components/settings-layout'
import { OverviewPanel } from '@/components/settings/overview-panel'
import { DomainsPanel } from '@/components/settings/domains-panel'
import { SourcesPanel } from '@/components/settings/sources-panel'
import { TasksPanel } from '@/components/settings/tasks-panel'
import { MonitorPanel } from '@/components/monitor/monitor-panel'

function SettingsInner() {
  const searchParams = useSearchParams()
  const tab = searchParams.get('tab') ?? 'overview'
  const domainIdParam = searchParams.get('domain_id')
  // 只有能转成正数才传入，否则按 null 处理，避免 NaN 透传给面板
  const parsedDomainId = domainIdParam ? Number(domainIdParam) : null
  const initialDomainId =
    parsedDomainId !== null && Number.isFinite(parsedDomainId) && parsedDomainId > 0
      ? parsedDomainId
      : null
  const valid = SETTINGS_SECTIONS.some((s) => s.id === tab) ? tab : 'overview'
  const tabLabel = SETTINGS_SECTIONS.find((s) => s.id === valid)?.label

  return (
    <SettingsLayout active={valid}>
      <PageTitle title={tabLabel ? `设置 · ${tabLabel}` : '设置'} />
      {valid === 'overview' && <OverviewPanel />}
      {valid === 'domains' && <DomainsPanel />}
      {valid === 'sources' && (
        <SourcesPanel initialDomainId={initialDomainId} />
      )}
      {valid === 'tasks' && <TasksPanel />}
      {valid === 'monitor' && (
        <div className="space-y-5">
          <div>
            <h1 className="text-2xl font-bold">系统监控</h1>
            <p className="text-sm text-muted-foreground">平台健康状态与实时告警</p>
          </div>
          <MonitorPanel />
        </div>
      )}
    </SettingsLayout>
  )
}

export default function SettingsPage() {
  return (
    <Suspense
      fallback={
        <SettingsLayout active="overview">
          <div className="py-20 text-center text-muted-foreground">加载中...</div>
        </SettingsLayout>
      }
    >
      <SettingsInner />
    </Suspense>
  )
}
