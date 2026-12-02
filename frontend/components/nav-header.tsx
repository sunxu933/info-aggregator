'use client'

import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { cn } from '@/lib/utils'
import { Newspaper, Search, Settings, LogOut, User, LayoutList, Landmark } from 'lucide-react'
import { useAuth } from '@/lib/auth-context'
import { Button } from '@/components/ui/button'

const READER_NAV = [
  { href: '/', label: '内容流', icon: LayoutList },
  { href: '/articles/daily', label: '每日Top20', icon: Newspaper },
  { href: '/policies', label: '新政速览', icon: Landmark },
  { href: '/search', label: '搜索', icon: Search },
]

export function NavHeader() {
  const pathname = usePathname()
  const router = useRouter()
  const { user, logout } = useAuth()

  if (pathname === '/login' || pathname === '/register') {
    return null
  }

  async function handleLogout() {
    try {
      await logout()
    } finally {
      router.push('/login')
    }
  }

  const isSettings = pathname === '/settings' || pathname.startsWith('/settings')

  return (
    <header className="sticky top-0 z-50 w-full border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
      <div className="container flex h-14 items-center px-6">
        <Link href="/" className="flex items-center gap-2 font-bold mr-8">
          <span className="flex h-5 w-5 items-center justify-center rounded bg-primary text-[10px] font-bold text-primary-foreground">
            IA
          </span>
          {/* 与小程序同一产品名 (此前 PC 叫 Info Aggregator, 两个端各叫各的) */}
          <span>IA秒知零一</span>
        </Link>
        <nav className="flex items-center gap-6 text-sm font-medium">
          {READER_NAV.map((item) => {
            const active = item.href === '/' ? pathname === '/' : pathname.startsWith(item.href)
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  'flex items-center gap-1.5 transition-colors hover:text-primary',
                  active ? 'text-primary' : 'text-muted-foreground',
                )}
              >
                <item.icon className="h-4 w-4" />
                {item.label}
              </Link>
            )
          })}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          <Link
            href="/settings"
            aria-label="设置"
            className={cn(
              'flex h-9 w-9 items-center justify-center rounded-lg border transition-colors',
              isSettings
                ? 'border-primary/40 bg-primary/10 text-primary'
                : 'border-border text-muted-foreground hover:bg-accent',
            )}
          >
            <Settings className="h-4 w-4" />
          </Link>
          {user && (
            <>
              <span className="flex items-center gap-1.5 text-sm text-muted-foreground">
                <User className="h-4 w-4" />
                {user.username}
                {user.role === 'admin' && (
                  <span className="rounded bg-primary/10 px-1.5 py-0.5 text-xs text-primary">admin</span>
                )}
                {user.role === 'demo' && (
                  <span className="rounded bg-muted px-1.5 py-0.5 text-xs">只读</span>
                )}
              </span>
              <Button variant="ghost" size="sm" onClick={handleLogout} className="gap-1.5">
                <LogOut className="h-4 w-4" />
                退出
              </Button>
            </>
          )}
        </div>
      </div>
    </header>
  )
}
