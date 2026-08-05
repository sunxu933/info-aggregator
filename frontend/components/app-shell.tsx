'use client'

import * as React from 'react'
import { usePathname } from 'next/navigation'
import { RequireAuth } from '@/components/require-auth'
import { GlobalAlertBanner } from '@/components/monitor/global-alert-banner'
import { useAuth } from '@/lib/auth-context'

const PUBLIC_PATHS = ['/login', '/register', '/monitor']

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  const { loading } = useAuth()

  const isPublic = PUBLIC_PATHS.includes(pathname)

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20 text-muted-foreground">
        加载中...
      </div>
    )
  }

  if (isPublic) {
    return <>{children}</>
  }

  return <RequireAuth><GlobalAlertBanner />{children}</RequireAuth>
}
