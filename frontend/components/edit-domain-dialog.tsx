'use client'

import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Save } from 'lucide-react'
import apiClient from '@/lib/api'
import { useToast } from '@/components/ui/use-toast'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { DomainFormFields } from '@/components/domain-form-fields'
import {
  createInitialValues,
  formatKeywordsForInput,
  parseKeywordsInput,
  type DomainFormValues,
} from '@/lib/domain-form'
import { invalidateDomainLists } from '@/lib/query-keys'

interface DomainLike {
  id: number
  name?: string
  description?: string | null
  keywords?: Record<string, number> | null
  status?: string
}

interface EditDomainDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** 现有领域数据，用于预填表单。 */
  domain: DomainLike | null
  /** 编辑成功后回调（用于关闭后做轻量提示）。 */
  onSuccess?: (updated: any) => void
}

export function EditDomainDialog({ open, onOpenChange, domain, onSuccess }: EditDomainDialogProps) {
  const queryClient = useQueryClient()
  const { toast } = useToast()

  const [values, setValues] = useState<DomainFormValues>(() => createInitialValues())
  const [initializedDomainId, setInitializedDomainId] = useState<number | null>(null)

  // 每次打开对话框（或 domain 切换）时，根据当前数据重新预填。
  if (open && domain && initializedDomainId !== domain.id) {
    setInitializedDomainId(domain.id)
    setValues(
      createInitialValues({
        name: domain.name ?? '',
        description: domain.description ?? '',
        keywordsInput: formatKeywordsForInput(domain.keywords),
        status: domain.status ?? 'active',
      }),
    )
  }
  if (!open && initializedDomainId !== null) {
    setInitializedDomainId(null)
  }

  const updateMutation = useMutation({
    mutationFn: (payload: any) => apiClient.domains.update(domain!.id, payload),
    onSuccess: (data) => {
      // 刷新全部展示领域列表的缓存 + 当前领域的详情/统计
      invalidateDomainLists(queryClient)
      queryClient.invalidateQueries({ queryKey: ['domain', domain!.id] })
      queryClient.invalidateQueries({ queryKey: ['domain-stats', domain!.id] })
      toast({
        title: '领域已更新',
        description: `「${data.name}」的修改已保存`,
      })
      onOpenChange(false)
      onSuccess?.(data)
    },
    onError: (err: Error) => {
      toast({
        title: '保存失败',
        description: err.message || '请稍后重试',
        variant: 'destructive',
      })
    },
  })

  const suggestMutation = useMutation({
    mutationFn: (params: { name: string; description?: string }) =>
      apiClient.domains.suggestKeywords({
        name: params.name,
        description: params.description || undefined,
        count: 8,
      }),
    onSuccess: (data: { keywords: Record<string, number>; count: number }) => {
      const formatted = Object.entries(data.keywords)
        .sort(([, a], [, b]) => b - a)
        .map(([term, weight]) => `${term}:${weight}`)
        .join(', ')
      setValues((prev) => ({ ...prev, keywordsInput: formatted }))
      toast({
        title: '已生成关键词',
        description: `AI 已推荐 ${data.count} 个关键词，可继续编辑调整`,
      })
    },
    onError: (err: Error) => {
      toast({
        title: 'AI 生成失败',
        description: err.message || '请稍后重试',
        variant: 'destructive',
      })
    },
  })

  function handleAiSuggest() {
    const trimmedName = values.name.trim()
    if (!trimmedName) {
      toast({
        title: '请先输入领域名称',
        description: 'AI 需要根据名称生成关键词',
        variant: 'destructive',
      })
      return
    }
    suggestMutation.mutate({
      name: trimmedName,
      description: values.description.trim(),
    })
  }

  function handleSubmit() {
    if (!domain) return
    const trimmedName = values.name.trim()
    if (!trimmedName) {
      toast({ title: '请输入领域名称', variant: 'destructive' })
      return
    }

    // PUT 支持部分更新；为避免误清空描述/关键词，仅在用户实际改动了对应字段时才发送。
    const payload: Record<string, any> = { name: trimmedName, status: values.status }

    const origDesc = (domain.description ?? '').trim()
    const newDesc = values.description.trim()
    if (newDesc !== origDesc) {
      payload.description = newDesc || null
    }

    const origKeywordsStr = formatKeywordsForInput(domain.keywords)
    if (values.keywordsInput.trim() !== origKeywordsStr) {
      payload.keywords = parseKeywordsInput(values.keywordsInput) ?? null
    }

    updateMutation.mutate(payload)
  }

  // domain 还没加载完成时不渲染表单（避免显示空内容闪烁）
  const ready = !!domain

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!updateMutation.isPending) {
          onOpenChange(next)
        }
      }}
    >
      <DialogContent className="sm:max-w-[500px]">
        <DialogHeader>
          <DialogTitle>编辑领域</DialogTitle>
          <DialogDescription>
            修改领域名称、描述、关键词与状态。留空描述或关键词表示清除。
          </DialogDescription>
        </DialogHeader>

        {ready && (
          <DomainFormFields
            values={values}
            onChange={setValues}
            isSubmitting={updateMutation.isPending}
            isSuggesting={suggestMutation.isPending}
            onAiSuggest={handleAiSuggest}
            aiSuggestHint="根据最新名称和描述重新生成关键词"
          />
        )}

        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={updateMutation.isPending}
          >
            取消
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={!ready || !values.name.trim() || updateMutation.isPending}
          >
            {updateMutation.isPending ? (
              <>保存中...</>
            ) : (
              <>
                <Save className="h-3 w-3 mr-1" /> 保存修改
              </>
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}