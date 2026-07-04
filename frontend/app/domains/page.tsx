'use client'

import { useMemo, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Card, CardContent } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { DomainCard } from '@/components/domain-card'
import { CreateDomainDialog } from '@/components/create-domain-dialog'
import { EditDomainDialog } from '@/components/edit-domain-dialog'
import { useToast } from '@/components/ui/use-toast'
import apiClient from '@/lib/api'

export default function DomainsPage() {
  const queryClient = useQueryClient()
  const { toast } = useToast()

  const [createOpen, setCreateOpen] = useState(false)
  const [editingId, setEditingId] = useState<number | null>(null)

  const { data: domains, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['domains'],
    queryFn: () => apiClient.domains.list(),
  })

  // 找到当前正在编辑的领域对象，传给 EditDomainDialog 用于预填表单
  const editingDomain = useMemo(
    () => domains?.items?.find((d: any) => d.id === editingId) ?? null,
    [domains, editingId],
  )

  // 领域删除：硬执行，后端若发现领域下还有信源会返 400，弹 toast 给旭哥看
  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiClient.domains.delete(id),
    onSuccess: (_data, id) => {
      queryClient.invalidateQueries({ queryKey: ['domains'] })
      toast({ title: '领域已删除', description: `领域 #${id} 已移除` })
    },
    onError: (err: any, id) => {
      // axios 错误对象结构：err.response.data.detail 是 FastAPI 的 detail 字符串
      const detail =
        err?.response?.data?.detail ||
        err?.message ||
        '未知错误'
      toast({
        title: `删除领域 #${id} 失败`,
        description: detail,
        variant: 'destructive',
      })
    },
  })

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-muted-foreground">加载中...</div>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="space-y-6">
        <div className="flex justify-between items-center">
          <div>
            <h1 className="text-3xl font-bold">领域管理</h1>
            <p className="text-muted-foreground">管理和配置资讯领域</p>
          </div>
        </div>
        <Card className="border-red-200 bg-red-50">
          <CardContent className="py-4">
            <p className="text-red-600 font-medium">加载领域数据失败</p>
            <p className="text-sm text-red-500 mt-1">{error?.message}</p>
            <Button variant="outline" size="sm" onClick={() => refetch()} className="mt-4">
              重试
            </Button>
          </CardContent>
        </Card>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-3xl font-bold">领域管理</h1>
          <p className="text-muted-foreground">管理和配置资讯领域</p>
        </div>
        <Button onClick={() => setCreateOpen(true)}>
          <Plus className="h-4 w-4 mr-1" /> 创建新领域
        </Button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {domains?.items?.map((domain: any) => (
          <DomainCard
            key={domain.id}
            domain={domain}
            onEdit={(id) => setEditingId(id)}
            onDelete={(id) => deleteMutation.mutate(id)}
          />
        ))}
      </div>

      {domains?.items?.length === 0 && (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-4">暂无领域</p>
            <Button onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4 mr-1" /> 创建第一个领域
            </Button>
          </CardContent>
        </Card>
      )}

      <CreateDomainDialog open={createOpen} onOpenChange={setCreateOpen} />

      <EditDomainDialog
        open={editingId !== null}
        onOpenChange={(open) => {
          if (!open) setEditingId(null)
        }}
        domain={editingDomain}
      />
    </div>
  )
}
