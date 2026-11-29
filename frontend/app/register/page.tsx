'use client'

import * as React from 'react'
import { useRouter } from 'next/navigation'
import Link from 'next/link'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useAuth } from '@/lib/auth-context'
import { PageTitle } from '@/components/page-title'
import apiClient from '@/lib/api'

export default function RegisterPage() {
  const router = useRouter()
  const { login } = useAuth()
  const [username, setUsername] = React.useState('')
  const [email, setEmail] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [loading, setLoading] = React.useState(false)
  const [error, setError] = React.useState('')
  // 注册成功但自动登录失败时置 true：错误文案旁给出登录入口
  const [needsManualLogin, setNeedsManualLogin] = React.useState(false)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    setNeedsManualLogin(false)
    if (password.length < 6) {
      setError('密码至少 6 位')
      return
    }
    setLoading(true)
    try {
      // 第一步：注册。只有这一步失败才是真正的「注册失败」
      try {
        await apiClient.auth.register({ username, email, password })
      } catch (err: any) {
        setError(err?.response?.data?.detail || '注册失败')
        return
      }
      // 第二步：自动登录。注册已成功，这步失败不能误报「注册失败」，
      // 提示手动登录并给出登录入口
      try {
        const data = await apiClient.auth.login({ username, password })
        login(data.user)
        router.push('/')
      } catch {
        setNeedsManualLogin(true)
        setError('注册成功，自动登录失败，请手动登录')
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] items-center justify-center px-4">
      <PageTitle title="注册" />
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle>注册</CardTitle>
          <CardDescription>创建账号，管理你自己的信息源</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="username">用户名</Label>
              <Input id="username" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="至少 3 个字符" required minLength={3} autoFocus />
            </div>
            <div className="space-y-2">
              <Label htmlFor="email">邮箱</Label>
              <Input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" required />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">密码</Label>
              <Input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="至少 6 位" required minLength={6} />
            </div>
            {error && (
              <p className="text-sm text-red-500">
                {error}
                {needsManualLogin && (
                  <>
                    {' '}
                    <Link href="/login" className="underline hover:no-underline">
                      前往登录
                    </Link>
                  </>
                )}
              </p>
            )}
            <Button type="submit" className="w-full" disabled={loading}>
              {loading ? '注册中...' : '注册并登录'}
            </Button>
            <p className="text-center text-sm text-muted-foreground">
              已有账号？{' '}
              <Link href="/login" className="text-primary hover:underline">登录</Link>
            </p>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
