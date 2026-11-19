'use client'

import { useState } from 'react'
import Link from 'next/link'
import { Pencil, Trash2 } from 'lucide-react'
import { parseApiDate } from '@/lib/time'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface DomainCardProps {
  domain: {
    id: number
    name: string
    description: string
    status: string
    keywords?: string[] | Record<string, number>
    created_at?: string
  }
  /**
   * 点击卡片右上角编辑按钮时触发。父组件负责打开编辑对话框。
   * 不传则不渲染编辑按钮。
   */
  onEdit?: (domainId: number) => void
  /**
   * 点击 Trash 按钮并完成二次确认后触发。父组件负责实际调用删除 API。
   * 不传则不渲染删除按钮。
   * 传入时，父组件应自行处理 loading / 成功 toast / 失败 toast，因为本组件
   * 不知道删除是否成功，也不知道是否要刷新列表。
   */
  onDelete?: (domainId: number) => void
}

export function DomainCard({ domain, onEdit, onDelete }: DomainCardProps) {
  const [deleteConfirm, setDeleteConfirm] = useState(false)

  // Handle keywords as either string[] or dict { keyword: score }
  const keywordList: string[] = Array.isArray(domain.keywords)
    ? domain.keywords
    : domain.keywords && typeof domain.keywords === 'object'
    ? Object.keys(domain.keywords)
    : []

  function handleEditClick(e: React.MouseEvent) {
    // 编辑按钮位于 Link 内部，必须阻止冒泡，否则会触发跳转
    e.preventDefault()
    e.stopPropagation()
    onEdit?.(domain.id)
  }

  function handleTrashClick(e: React.MouseEvent) {
    // 同编辑按钮：必须阻止 Link 跳转
    e.preventDefault()
    e.stopPropagation()
    setDeleteConfirm(true)
  }

  function handleConfirmDelete() {
    setDeleteConfirm(false)
    onDelete?.(domain.id)
  }

  return (
    <>
      <Link href={`/domains/${domain.id}`}>
        <Card className="hover:shadow-lg transition-all cursor-pointer h-full border-border/50 hover:border-primary/50 relative group">
          <CardHeader>
            <div className="flex justify-between items-start gap-3">
              <CardTitle className="text-lg line-clamp-1">{domain.name || '未命名领域'}</CardTitle>
              <div className="flex items-center gap-1 shrink-0">
                <Badge variant={domain.status === 'active' ? 'default' : 'secondary'}>
                  {domain.status === 'active' ? '活跃' : '暂停'}
                </Badge>
                {onEdit && (
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 opacity-0 group-hover:opacity-100 transition-opacity"
                    onClick={handleEditClick}
                    title="编辑领域"
                    aria-label="编辑领域"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </Button>
                )}
                {onDelete && (
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 opacity-0 group-hover:opacity-100 transition-opacity hover:bg-red-50 hover:text-red-600"
                    onClick={handleTrashClick}
                    title="删除领域"
                    aria-label="删除领域"
                  >
                    <Trash2 className="h-3.5 w-3.5 text-red-500" />
                  </Button>
                )}
              </div>
            </div>
            <CardDescription className="mt-2 line-clamp-2">
              {domain.description || '暂无描述'}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="space-y-2 text-sm">
              {keywordList.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {keywordList.slice(0, 3).map((keyword, index) => (
                    <Badge key={index} variant="outline" className="text-xs">
                      {keyword}
                    </Badge>
                  ))}
                  {keywordList.length > 3 && (
                    <Badge variant="outline" className="text-xs">
                      +{keywordList.length - 3}
                    </Badge>
                  )}
                </div>
              )}
              {domain.created_at && (
                <div className="text-muted-foreground text-xs">
                  创建于 {parseApiDate(domain.created_at).toLocaleDateString('zh-CN')}
                </div>
              )}
            </div>
          </CardContent>
        </Card>
      </Link>

      {/* 删除确认弹窗：和 Link 平级渲染，避免受 Link 事件冒泡影响 */}
      <Dialog open={deleteConfirm} onOpenChange={setDeleteConfirm}>
        <DialogContent className="sm:max-w-[400px]">
          <DialogHeader>
            <DialogTitle>确认删除领域</DialogTitle>
            <DialogDescription>
              确定要删除领域「{domain.name || '未命名领域'}」吗？此操作不可撤销。
              <br />
              <span className="text-amber-600 text-xs">
                若该领域下还存在信源，后端将拒绝删除，请先处理信源。
              </span>
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteConfirm(false)}>
              取消
            </Button>
            <Button variant="destructive" onClick={handleConfirmDelete}>
              删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
