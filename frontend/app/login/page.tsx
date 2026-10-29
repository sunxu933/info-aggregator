'use client'

import * as React from 'react'
import { useRouter } from 'next/navigation'
import Link from 'next/link'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useAuth } from '@/lib/auth-context'
import apiClient from '@/lib/api'

export default function LoginPage() {
  const router = useRouter()
  const { login } = useAuth()
  const [username, setUsername] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [loading, setLoading] = React.useState(false)
  const [error, setError] = React.useState('')

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const data = await apiClient.auth.login({ username, password })
      login(data.access_token, data.user)
      router.push('/')
    } catch (err: any) {
      setError(err?.response?.data?.detail || '登录失败，请检查用户名和密码')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] items-center justify-center px-4">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>登录</CardTitle>
          <CardDescription>输入账号密码登录平台</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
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
              {process.env.NEXT_PUBLIC_SHOW_TEST_ACCOUNT !== 'false' && (
                <p className="mt-1">
                  本地实测账号：<span className="font-mono">admin / Admin@123456</span>
                  <span className="ml-1 opacity-80">
                    （管理员，拥有全部领域；部署到非本机环境时用
                    NEXT_PUBLIC_SHOW_TEST_ACCOUNT=false 关闭）
                  </span>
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
