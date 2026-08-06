'use client'

import Link from 'next/link'
import {
  LayoutDashboard,
  Globe,
  Rss,
  Zap,
  Activity,
  type LucideIcon,
} from 'lucide-react'
import { cn } from '@/lib/utils'

export const SETTINGS_SECTIONS: Array<{
  id: string
  label: string
  icon: LucideIcon
}> = [
  { id: 'overview', label: '概览', icon: LayoutDashboard },
  { id: 'domains', label: '领域管理', icon: Globe },
  { id: 'sources', label: '信源管理', icon: Rss },
  { id: 'tasks', label: '采集与任务', icon: Zap },
  { id: 'monitor', label: '系统监控', icon: Activity },
]

interface SettingsLayoutProps {
  active: string
  children: React.ReactNode
}

/** 设置中心外壳：左侧分区导航 + 右侧内容区，URL 以 ?tab= 同步 */
export function SettingsLayout({ active, children }: SettingsLayoutProps) {
  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] gap-0">
      <aside className="w-52 shrink-0 border-r border-border bg-muted/30 px-3 py-5">
        <nav className="space-y-1">
          {SETTINGS_SECTIONS.map((section) => {
            const Icon = section.icon
            return (
              <Link
                key={section.id}
                href={`/settings?tab=${section.id}`}
                className={cn(
                  'flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors',
                  active === section.id
                    ? 'bg-primary/10 font-medium text-primary'
                    : 'text-muted-foreground hover:bg-accent hover:text-foreground',
                )}
              >
                <Icon className="h-4 w-4" />
                {section.label}
              </Link>
            )
          })}
        </nav>
      </aside>
      <div className="min-w-0 flex-1 px-6 py-6">{children}</div>
    </div>
  )
}
