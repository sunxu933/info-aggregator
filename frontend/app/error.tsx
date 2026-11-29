'use client'

import Link from 'next/link'
import { useEffect } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'

/**
 * 路由级错误边界: 渲染抛错时给用户一个可操作的页面,
 * 而不是 Next 的默认黑屏报错 (此前 app/ 下没有 error.tsx)。
 */
export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    console.error('页面渲染出错:', error)
  }, [error])

  return (
    <Card className="mx-auto mt-10 max-w-lg">
      <CardContent className="space-y-3 py-10 text-center">
        <p className="text-lg font-semibold">页面出错了</p>
        <p className="text-sm text-muted-foreground">
          {error.message || '发生了意外错误，请稍后重试'}
        </p>
        <div className="flex justify-center gap-2 pt-2">
          <Button onClick={reset}>重试</Button>
          <Button variant="outline" asChild>
            <Link href="/">返回内容流</Link>
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
