'use client'

import { MonitorPanel } from '@/components/monitor/monitor-panel'

export default function MonitorPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">系统监控</h1>
        <p className="text-muted-foreground">平台健康状态与实时告警（已整合至仪表板）</p>
      </div>
      <MonitorPanel />
    </div>
  )
}
