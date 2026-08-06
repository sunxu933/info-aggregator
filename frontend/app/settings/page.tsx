'use client'

import { Suspense } from 'react'
import { useSearchParams } from 'next/navigation'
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
  const valid = SETTINGS_SECTIONS.some((s) => s.id === tab) ? tab : 'overview'

  return (
    <SettingsLayout active={valid}>
      {valid === 'overview' && <OverviewPanel />}
      {valid === 'domains' && <DomainsPanel />}
      {valid === 'sources' && (
        <SourcesPanel initialDomainId={domainIdParam ? Number(domainIdParam) : null} />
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
