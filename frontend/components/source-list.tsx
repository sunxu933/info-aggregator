'use client'

import { useQuery } from '@tanstack/react-query'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { ExternalLink } from 'lucide-react'
import apiClient from '@/lib/api'

interface SourceListProps {
  domainId: number
}

export function SourceList({ domainId }: SourceListProps) {
  const { data: sources, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['sources', domainId],
    queryFn: () => apiClient.sources.list({ domain_id: domainId }),
    enabled: !!domainId
  })

  if (isLoading) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <div className="text-muted-foreground">加载中...</div>
        </CardContent>
      </Card>
    )
  }

  if (isError) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <p className="text-red-500 mb-2">加载信源失败</p>
          <p className="text-sm text-muted-foreground">{error?.message}</p>
          <Button variant="outline" size="sm" onClick={() => refetch()} className="mt-4">
            重试
          </Button>
        </CardContent>
      </Card>
    )
  }

  if (!sources?.items || sources.items.length === 0) {
    return (
      <Card>
        <CardContent className="py-12 text-center">
          <p className="text-muted-foreground">暂无信源</p>
        </CardContent>
      </Card>
    )
  }

  return (
    <div className="rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>名称</TableHead>
            <TableHead>类型</TableHead>
            <TableHead>质量分数</TableHead>
            <TableHead>状态</TableHead>
            <TableHead>最后采集</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {sources.items.map((source: any) => (
            <TableRow key={source.id}>
              <TableCell>
                <a
                  href={source.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1 hover:text-primary transition-colors"
                >
                  {source.name}
                  <ExternalLink className="h-3 w-3 text-muted-foreground" />
                </a>
              </TableCell>
              <TableCell>
                <Badge variant="outline" className="text-xs">
                  {source.source_type || 'unknown'}
                </Badge>
              </TableCell>
              <TableCell>
                {source.quality_score !== undefined && source.quality_score !== null ? (
                  <span className={source.quality_score >= 0.7 ? 'text-green-600' : 'text-yellow-600'}>
                    {source.quality_score.toFixed(2)}
                  </span>
                ) : (
                  <span className="text-muted-foreground">N/A</span>
                )}
              </TableCell>
              <TableCell>
                <Badge variant={source.status === 'active' ? 'default' : 'secondary'} className="text-xs">
                  {source.status}
                </Badge>
              </TableCell>
              <TableCell className="text-sm text-muted-foreground">
                {source.last_fetched_at
                  ? new Date(source.last_fetched_at).toLocaleDateString('zh-CN')
                  : '从未'}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
