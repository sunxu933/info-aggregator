'use client'

import { Loader2, Sparkles } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

// 关键词串解析/格式化等纯逻辑已拆到 lib/domain-form.ts (单测友好)
import type { DomainFormValues } from '@/lib/domain-form'

export type { DomainFormValues } from '@/lib/domain-form'

interface DomainFormFieldsProps {
  values: DomainFormValues
  onChange: (next: DomainFormValues) => void
  /** 主操作 mutation 进行中（创建 / 更新），用于禁用主输入。 */
  isSubmitting?: boolean
  /** AI 关键词生成进行中，用于禁用 AI 按钮。 */
  isSuggesting?: boolean
  /** 点击 AI 生成按钮的回调；不提供则按钮不渲染。 */
  onAiSuggest?: () => void
  /** AI 按钮 disabled 原因（hover 提示）。 */
  aiSuggestHint?: string
}

/**
 * 领域创建/编辑共用的表单字段。
 *
 * 设计要点：
 * - 完全受控：所有状态由父组件 useState 管理，UI 只负责渲染与发出变更意图
 * - 副作用（toast、API 调用）由父组件处理，便于复用且职责清晰
 * - 关键词以字符串形式双向流通，由父组件在提交时解析为 {term: weight}
 */
export function DomainFormFields({
  values,
  onChange,
  isSubmitting = false,
  isSuggesting = false,
  onAiSuggest,
  aiSuggestHint,
}: DomainFormFieldsProps) {
  const { name, description, keywordsInput, status } = values

  return (
    <div className="grid gap-4 py-4">
      <div className="grid grid-cols-4 items-center gap-4">
        <label htmlFor="domain-name" className="text-sm font-medium text-right">
          名称 <span className="text-red-500">*</span>
        </label>
        <Input
          id="domain-name"
          className="col-span-3"
          placeholder="例如：地产科技化 PropTech"
          value={name}
          onChange={(e) => onChange({ ...values, name: e.target.value })}
          maxLength={100}
          disabled={isSubmitting}
          autoFocus
        />
      </div>

      <div className="grid grid-cols-4 items-start gap-4">
        <label htmlFor="domain-description" className="text-sm font-medium text-right pt-2">
          描述
        </label>
        <Textarea
          id="domain-description"
          className="col-span-3"
          placeholder="可选：领域的详细描述"
          value={description}
          onChange={(e) => onChange({ ...values, description: e.target.value })}
          rows={3}
          disabled={isSubmitting}
        />
      </div>

      <div className="grid grid-cols-4 items-start gap-4">
        <label htmlFor="domain-keywords" className="text-sm font-medium text-right pt-2">
          关键词
        </label>
        <div className="col-span-3 space-y-1">
          <div className="flex gap-2">
            <Input
              id="domain-keywords"
              placeholder="例如：AI, BIM, PropTech"
              value={keywordsInput}
              onChange={(e) => onChange({ ...values, keywordsInput: e.target.value })}
              disabled={isSubmitting}
              className="flex-1"
            />
            {onAiSuggest && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onAiSuggest}
                disabled={isSubmitting || isSuggesting || !name.trim()}
                className="shrink-0 gap-1"
                title={!name.trim() ? '请先填写领域名称' : aiSuggestHint || 'AI 自动生成关键词'}
              >
                {isSuggesting ? (
                  <>
                    <Loader2 className="h-3 w-3 animate-spin" />
                    生成中
                  </>
                ) : (
                  <>
                    <Sparkles className="h-3 w-3" />
                    AI 生成
                  </>
                )}
              </Button>
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            用逗号分隔。带权重：<code className="text-xs">AI:0.9, BIM:0.7</code>
          </p>
        </div>
      </div>

      <div className="grid grid-cols-4 items-center gap-4">
        <label htmlFor="domain-status" className="text-sm font-medium text-right">
          状态
        </label>
        <Select
          value={status}
          onValueChange={(v) => onChange({ ...values, status: v })}
          disabled={isSubmitting}
        >
          <SelectTrigger id="domain-status" className="col-span-3">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="active">活跃</SelectItem>
            <SelectItem value="paused">暂停</SelectItem>
            <SelectItem value="archived">已归档</SelectItem>
          </SelectContent>
        </Select>
      </div>
    </div>
  )
}
