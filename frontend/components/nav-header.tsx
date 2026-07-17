'use client'

import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { cn } from '@/lib/utils'
import { Globe, Newspaper, LayoutDashboard, Activity, LogOut, User } from 'lucide-react'
import { useAuth } from '@/lib/auth-context'
import { Button } from '@/components/ui/button'

const navItems = [
  { href: '/', label: '首页', icon: Activity },
  { href: '/dashboard', label: '仪表板', icon: LayoutDashboard },
  { href: '/domains', label: '领域', icon: Globe },
  { href: '/articles/daily', label: '每日Top20', icon: Newspaper },
]

export function NavHeader() {
  const pathname = usePathname()
  const router = useRouter()
  const { user, logout } = useAuth()

  if (pathname === '/login' || pathname === '/register') {
    return null
  }

  function handleLogout() {
    logout()
    router.push('/login')
  }

  return (
    <header className="sticky top-0 z-50 w-full border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/60">
      <div className="container flex h-14 items-center px-6">
        <Link href="/" className="flex items-center gap-2 font-bold mr-8">
          <Activity className="h-5 w-5" />
          <span>Info Aggregator</span>
        </Link>
        <nav className="flex items-center gap-6 text-sm font-medium">
          {navItems.map((item) => (
            <Link key={item.href} href={item.href}
              className={cn('flex items-center gap-1.5 transition-colors hover:text-primary',
                pathname === item.href ? 'text-primary' : 'text-muted-foreground')}>
              <item.icon className="h-4 w-4" />
              {item.label}
            </Link>
          ))}
        </nav>
        {user && (
          <div className="ml-auto flex items-center gap-3">
            <span className="flex items-center gap-1.5 text-sm text-muted-foreground">
              <User className="h-4 w-4" />
              {user.username}
              {user.role === 'admin' && (
                <span className="rounded bg-primary/10 px-1.5 py-0.5 text-xs text-primary">admin</span>
              )}
            </span>
            <Button variant="ghost" size="sm" onClick={handleLogout} className="gap-1.5">
              <LogOut className="h-4 w-4" />
              退出
            </Button>
          </div>
        )}
      </div>
    </header>
  )
}
