'use client'

import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { ExternalLink, Plus, Pencil, Trash2, RefreshCw } from 'lucide-react'
import apiClient from '@/lib/api'
import { useToast } from '@/components/ui/use-toast'

interface SourceListProps {
  domainId: number
}

export function SourceList({ domainId }: SourceListProps) {
  const queryClient = useQueryClient()
  const { toast } = useToast()

  // Dialog state
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editingSource, setEditingSource] = useState<any>(null)
  const [deleteConfirm, setDeleteConfirm] = useState<number | null>(null)

  // Form state
  const [formName, setFormName] = useState('')
  const [formUrl, setFormUrl] = useState('')
  const [formRssUrl, setFormRssUrl] = useState('')
  const [formFetchStrategy, setFormFetchStrategy] = useState('web_scrape')
  const [formSourceType, setFormSourceType] = useState('news')
  const [formStatus, setFormStatus] = useState('active')

  // 视图过滤：默认只看活跃（避免 audit 时把 quarantined 混着看），勾选后才会拉全部源
  const [showInactive, setShowInactive] = useState(false)

  const { data: sources, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['sources', domainId, showInactive],
    queryFn: () =>
      apiClient.sources.list({
        domain_id: domainId,
        // 默认只看活跃源；勾选 "显示停用" 才把 quarantined 列出来审计
        ...(showInactive ? {} : { is_active: true }),
      }),
    enabled: !!domainId,
  })

  const saveMutation = useMutation({
    mutationFn: (data: any) => {
      if (editingSource) {
        return apiClient.sources.update(editingSource.id, data)
      }
      return apiClient.sources.create({ ...data, domain_id: domainId })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sources', domainId] })
      setDialogOpen(false)
      resetForm()
      toast({ title: editingSource ? '信源已更新' : '信源已创建' })
    },
    onError: (err: Error) => {
      toast({ title: '操作失败', description: err.message, variant: 'destructive' })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => apiClient.sources.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['sources', domainId] })
      setDeleteConfirm(null)
      toast({ title: '信源已删除' })
    },
    onError: (err: Error) => {
      toast({ title: '删除失败', description: err.message, variant: 'destructive' })
    },
  })

  const fetchMutation = useMutation({
    mutationFn: (id: number) => apiClient.sources.triggerFetch(id),
    onSuccess: () => {
      toast({ title: '采集任务已触发' })
    },
    onError: (err: Error) => {
      toast({ title: '触发失败', description: err.message, variant: 'destructive' })
    },
  })

  function resetForm() {
    setFormName('')
    setFormUrl('')
    setFormRssUrl('')
    setFormFetchStrategy('web_scrape')
    setFormSourceType('news')
    setFormStatus('active')
    setEditingSource(null)
  }

  function openAddDialog() {
    resetForm()
    setEditingSource(null)
    setDialogOpen(true)
  }

  function openEditDialog(source: any) {
    setEditingSource(source)
    setFormName(source.name || '')
    setFormUrl(source.url || '')
    setFormRssUrl(source.rss_url || '')
    setFormFetchStrategy(source.fetch_strategy || 'web_scrape')
    setFormSourceType(source.source_type || 'news')
    setFormStatus(source.status || 'active')
    setDialogOpen(true)
  }

  function handleSave() {
    if (!formName.trim() || !formUrl.trim()) return
    saveMutation.mutate({
      name: formName.trim(),
      url: formUrl.trim(),
      rss_url: formRssUrl.trim() || null,
      fetch_strategy: formFetchStrategy,
      source_type: formSourceType,
      status: formStatus,
    })
  }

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

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex justify-between items-center">
        <div className="flex items-center gap-3">
          <p className="text-sm text-muted-foreground">
            {showInactive
              ? `全部信源 ${sources?.items?.length ?? 0} 个（含 quarantined 审计）`
              : `活跃信源 ${sources?.items?.length ?? 0} 个`}
          </p>
          <label className="flex items-center gap-1 text-xs text-muted-foreground cursor-pointer">
            <input
              type="checkbox"
              className="h-3 w-3 rounded border-input"
              checked={showInactive}
              onChange={(e) => setShowInactive(e.target.checked)}
            />
            显示停用
          </label>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => refetch()}>
            <RefreshCw className="h-3 w-3 mr-1" /> 刷新
          </Button>
          <Button size="sm" onClick={openAddDialog}>
            <Plus className="h-3 w-3 mr-1" /> 新增信源
          </Button>
        </div>
      </div>

      {/* Empty state */}
      {(!sources?.items || sources.items.length === 0) && (
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-muted-foreground mb-4">暂无信源</p>
            <Button size="sm" onClick={openAddDialog}>
              <Plus className="h-3 w-3 mr-1" /> 添加第一个信源
            </Button>
          </CardContent>
        </Card>
      )}

      {/* Table */}
      {sources?.items && sources.items.length > 0 && (
        <div className="rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>名称</TableHead>
                <TableHead>URL</TableHead>
                <TableHead>获取策略</TableHead>
                <TableHead>类型</TableHead>
                <TableHead>状态</TableHead>
                <TableHead className="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sources.items.map((source: any) => (
                <TableRow key={source.id}>
                  <TableCell className="font-medium">
                    <a
                      href={source.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-1 hover:text-primary transition-colors"
                    >
                      {source.name}
                      <ExternalLink className="h-3 w-3 text-muted-foreground shrink-0" />
                    </a>
                  </TableCell>
                  <TableCell className="text-sm text-muted-foreground max-w-[200px] truncate">
                    {source.url}
                  </TableCell>
                  <TableCell>
                    <Badge variant="outline" className="text-xs">
                      {source.fetch_strategy || 'rss'}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant="outline" className="text-xs">
                      {source.source_type || '?'}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Badge variant={source.status === 'active' ? 'default' : 'secondary'} className="text-xs">
                      {source.status === 'active' ? '活跃' : source.status}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => fetchMutation.mutate(source.id)}
                        title="触发采集"
                      >
                        <RefreshCw className="h-3 w-3" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => openEditDialog(source)}
                        title="编辑"
                      >
                        <Pencil className="h-3 w-3" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={() => setDeleteConfirm(source.id)}
                        title="删除"
                      >
                        <Trash2 className="h-3 w-3 text-red-500" />
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {/* Add/Edit Dialog */}
      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent className="sm:max-w-[500px]">
          <DialogHeader>
            <DialogTitle>{editingSource ? '编辑信源' : '新增信源'}</DialogTitle>
            <DialogDescription>
              配置信息源的基本信息和获取方式
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 py-4">
            <div className="grid grid-cols-4 items-center gap-4">
              <label className="text-sm font-medium text-right">名称</label>
              <Input
                className="col-span-3"
                placeholder="信源名称"
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-4 items-center gap-4">
              <label className="text-sm font-medium text-right">URL</label>
              <Input
                className="col-span-3"
                placeholder="https://..."
                value={formUrl}
                onChange={(e) => setFormUrl(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-4 items-center gap-4">
              <label className="text-sm font-medium text-right">RSS URL</label>
              <Input
                className="col-span-3"
                placeholder="(可选) RSS feed 地址"
                value={formRssUrl}
                onChange={(e) => setFormRssUrl(e.target.value)}
              />
            </div>
            <div className="grid grid-cols-4 items-center gap-4">
              <label className="text-sm font-medium text-right">获取策略</label>
              <Select value={formFetchStrategy} onValueChange={setFormFetchStrategy}>
                <SelectTrigger className="col-span-3">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="rss">RSS 订阅</SelectItem>
                  <SelectItem value="web_scrape">网页爬取</SelectItem>
                  <SelectItem value="search">搜索补充</SelectItem>
                  <SelectItem value="api">API 接入</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid grid-cols-4 items-center gap-4">
              <label className="text-sm font-medium text-right">类型</label>
              <Select value={formSourceType} onValueChange={setFormSourceType}>
                <SelectTrigger className="col-span-3">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="rss">RSS</SelectItem>
                  <SelectItem value="news">新闻</SelectItem>
                  <SelectItem value="blog">博客</SelectItem>
                  <SelectItem value="web">网页</SelectItem>
                  <SelectItem value="api">API</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="grid grid-cols-4 items-center gap-4">
              <label className="text-sm font-medium text-right">状态</label>
              <Select value={formStatus} onValueChange={setFormStatus}>
                <SelectTrigger className="col-span-3">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="active">活跃</SelectItem>
                  <SelectItem value="paused">暂停</SelectItem>
                  <SelectItem value="pending">待审核</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialogOpen(false)}>
              取消
            </Button>
            <Button onClick={handleSave} disabled={!formName.trim() || !formUrl.trim() || saveMutation.isPending}>
              {editingSource ? '保存' : '创建'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Dialog */}
      <Dialog open={deleteConfirm !== null} onOpenChange={(open) => !open && setDeleteConfirm(null)}>
        <DialogContent className="sm:max-w-[400px]">
          <DialogHeader>
            <DialogTitle>确认删除</DialogTitle>
            <DialogDescription>
              确定要删除这个信源吗？相关的文章不会被删除，但该信源将不再被采集。
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteConfirm(null)}>
              取消
            </Button>
            <Button
              variant="destructive"
              onClick={() => deleteConfirm && deleteMutation.mutate(deleteConfirm)}
              disabled={deleteMutation.isPending}
            >
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
