'use client'

import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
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
  parseKeywordsInput,
  type DomainFormValues,
} from '@/lib/domain-form'
import { invalidateDomainLists } from '@/lib/query-keys'

interface CreateDomainDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSuccess?: (domain: any) => void
}

export function CreateDomainDialog({ open, onOpenChange, onSuccess }: CreateDomainDialogProps) {
  const queryClient = useQueryClient()
  const { toast } = useToast()

  const [values, setValues] = useState<DomainFormValues>(() => createInitialValues())

  const reset = () => setValues(createInitialValues())

  const createMutation = useMutation({
    mutationFn: (payload: any) => apiClient.domains.create(payload),
    onSuccess: (data) => {
      // 刷新全部展示领域列表的缓存 (各页面缓存键不同, ['domains'] 谁都不命中)
      invalidateDomainLists(queryClient)
      toast({ title: '领域已创建', description: `「${data.name}」已成功创建` })
      reset()
      onOpenChange(false)
      onSuccess?.(data)
    },
    onError: (err: Error) => {
      toast({
        title: '创建失败',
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
    const trimmedName = values.name.trim()
    if (!trimmedName) {
      toast({ title: '请输入领域名称', variant: 'destructive' })
      return
    }

    createMutation.mutate({
      name: trimmedName,
      description: values.description.trim() || null,
      keywords: parseKeywordsInput(values.keywordsInput) ?? null,
      status: values.status,
    })
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!createMutation.isPending) {
          if (!next) reset()
          onOpenChange(next)
        }
      }}
    >
      <DialogContent className="sm:max-w-[500px]">
        <DialogHeader>
          <DialogTitle>创建新领域</DialogTitle>
          <DialogDescription>
            创建一个新的资讯领域，可用于配置信源、关键词和质量评分
          </DialogDescription>
        </DialogHeader>

        <DomainFormFields
          values={values}
          onChange={setValues}
          isSubmitting={createMutation.isPending}
          isSuggesting={suggestMutation.isPending}
          onAiSuggest={handleAiSuggest}
          aiSuggestHint="根据名称和描述 AI 自动生成关键词"
        />

        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={createMutation.isPending}
          >
            取消
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={!values.name.trim() || createMutation.isPending}
          >
            {createMutation.isPending ? (
              <>创建中...</>
            ) : (
              <>
                <Plus className="h-3 w-3 mr-1" /> 创建领域
              </>
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}