import Link from 'next/link'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'

export default function NotFound() {
  return (
    <Card className="mx-auto mt-10 max-w-lg">
      <CardContent className="space-y-3 py-10 text-center">
        <p className="text-lg font-semibold">页面不存在</p>
        <p className="text-sm text-muted-foreground">
          你访问的地址不存在或已被移动。
        </p>
        <div className="flex justify-center gap-2 pt-2">
          <Button asChild>
            <Link href="/">返回内容流</Link>
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
