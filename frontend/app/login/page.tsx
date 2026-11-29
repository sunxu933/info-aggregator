'use client'

import * as React from 'react'
import { useRouter } from 'next/navigation'
import { useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useAuth } from '@/lib/auth-context'
import { PageTitle } from '@/components/page-title'
import apiClient from '@/lib/api'

function LoginInner() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const { login } = useAuth()
  const [username, setUsername] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [loading, setLoading] = React.useState(false)
  const [error, setError] = React.useState('')
  // 401 拦截器跳转时带的参数: 登录成功后回到原页面, 并提示会话已过期
  const nextParam = searchParams.get('next')
  const expired = searchParams.get('expired') === '1'
  // 只允许站内路径, 防开放重定向
  const next =
    nextParam && nextParam.startsWith('/') && !nextParam.startsWith('//') ? nextParam : null

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const data = await apiClient.auth.login({ username, password })
      login(data.user)
      router.push(next || '/')
    } catch (err: any) {
      setError(err?.response?.data?.detail || '登录失败，请检查用户名和密码')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] items-center justify-center px-4">
      <PageTitle title="登录" />
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>登录</CardTitle>
          <CardDescription>输入账号密码登录平台</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            {expired && (
              <p className="text-sm text-amber-600">登录已过期，请重新登录</p>
            )}
            <div className="space-y-2">
              <Label htmlFor="username">用户名 / 邮箱</Label>
              <Input
                id="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="用户名或邮箱"
                required
                autoFocus
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">密码</Label>
              <Input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="密码"
                required
              />
            </div>

            {error && <p className="text-sm text-red-500">{error}</p>}

            <Button type="submit" className="w-full" disabled={loading}>
              {loading ? '登录中...' : '登录'}
            </Button>

            <div className="rounded-md border border-dashed bg-muted/40 p-3 text-xs text-muted-foreground">
              <p className="font-medium text-foreground">登录说明</p>
              <p className="mt-1">首次使用请先注册账号；管理员账号由后端管理员创建。</p>
              {/* 默认不显示测试账号: 生产口令不能出现在页面源码里。
                  仅当显式设置 NEXT_PUBLIC_SHOW_TEST_ACCOUNT=true 时展示 */}
              {process.env.NEXT_PUBLIC_SHOW_TEST_ACCOUNT === 'true' && (
                <p className="mt-1">
                  测试账号：<span className="font-mono">admin / Admin@123456</span>
                  <span className="ml-1 opacity-80">（管理员）</span>
                </p>
              )}
            </div>

            <p className="text-center text-sm text-muted-foreground">
              没有账号？{' '}
              <Link href="/register" className="text-primary hover:underline">注册</Link>
            </p>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}

export default function LoginPage() {
  // useSearchParams 需要 Suspense 边界 (Next 14 对静态预渲染页面的要求)
  return (
    <React.Suspense
      fallback={
        <div className="flex min-h-[calc(100vh-3.5rem)] items-center justify-center text-muted-foreground">
          加载中...
        </div>
      }
    >
      <LoginInner />
    </React.Suspense>
  )
}
