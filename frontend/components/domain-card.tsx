import Link from 'next/link'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'

interface DomainCardProps {
  domain: {
    id: number
    name: string
    description: string
    status: string
    keywords?: string[]
    created_at?: string
  }
}

export function DomainCard({ domain }: DomainCardProps) {
  return (
    <Link href={`/domains/${domain.id}`}>
      <Card className="hover:shadow-lg transition-all cursor-pointer h-full border-border/50 hover:border-primary/50">
        <CardHeader>
          <div className="flex justify-between items-start gap-3">
            <CardTitle className="text-lg line-clamp-1">{domain.name}</CardTitle>
            <Badge variant={domain.status === 'active' ? 'default' : 'secondary'} className="shrink-0">
              {domain.status === 'active' ? '活跃' : '暂停'}
            </Badge>
          </div>
          <CardDescription className="mt-2 line-clamp-2">
            {domain.description || '暂无描述'}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="space-y-2 text-sm">
            {domain.keywords && domain.keywords.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {domain.keywords.slice(0, 3).map((keyword, index) => (
                  <Badge key={index} variant="outline" className="text-xs">
                    {keyword}
                  </Badge>
                ))}
                {domain.keywords.length > 3 && (
                  <Badge variant="outline" className="text-xs">
                    +{domain.keywords.length - 3}
                  </Badge>
                )}
              </div>
            )}
            {domain.created_at && (
              <div className="text-muted-foreground text-xs">
                创建于 {new Date(domain.created_at).toLocaleDateString('zh-CN')}
              </div>
            )}
          </div>
        </CardContent>
      </Card>
    </Link>
  )
}
