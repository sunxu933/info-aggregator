'use client'

import { useState } from 'react'
import { ThumbsDown, ThumbsUp, Ban, CheckCircle2, Gauge } from 'lucide-react'
import { Textarea } from '@/components/ui/textarea'

export interface FeedbackValues {
  relevance_score: number
  quality_score: number
  notes?: string
}

interface FeedbackFormProps {
  articleId?: number
  onSubmit?: (feedback: FeedbackValues) => Promise<void> | void
}

// Relevance quick actions. These are the primary verdict: they drive the
// "hide from Top20" behaviour for the low scores.
const RELEVANCE_ACTIONS = [
  {
    value: 1,
    label: '差',
    Icon: ThumbsDown,
    aria: '差评,从 Top20 移除该文章',
    hoverClass: 'hover:text-red-600 hover:bg-red-50',
  },
  {
    value: 3,
    label: '一般',
    Icon: Ban,
    aria: '相关性一般',
    hoverClass: 'hover:text-orange-600 hover:bg-orange-50',
  },
  {
    value: 5,
    label: '好',
    Icon: ThumbsUp,
    aria: '好评',
    hoverClass: 'hover:text-green-600 hover:bg-green-50',
  },
] as const

// Quality is a *separate* dimension from relevance: an article can be highly
// relevant yet badly written. Previously the UI copied relevance into
// quality_score, so the quality signal collected from users was meaningless.
const QUALITY_ACTIONS = [
  { value: 1, label: '差' },
  { value: 3, label: '一般' },
  { value: 5, label: '好' },
] as const

export function FeedbackForm({ articleId: _articleId, onSubmit }: FeedbackFormProps) {
  const [notes, setNotes] = useState('')
  const [quality, setQuality] = useState<number | null>(null)
  const [showNotes, setShowNotes] = useState(false)
  const [submitted, setSubmitted] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  const handleQuick = async (value: number) => {
    if (submitting) return
    setSubmitting(true)
    try {
      if (onSubmit) {
        await onSubmit({
          relevance_score: value,
          // Fall back to the relevance verdict when the user did not pick a
          // quality rating, but keep the two dimensions independent.
          quality_score: quality ?? value,
          notes: notes || undefined,
        })
      }
      setSubmitted(true)
      setTimeout(() => {
        setSubmitted(false)
        setNotes('')
        setQuality(null)
        setShowNotes(false)
      }, 3000)
    } catch {
      // 父组件已弹 toast;此处保持表单可用
    } finally {
      setSubmitting(false)
    }
  }

  if (submitted) {
    return (
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground py-1">
        <CheckCircle2 className="h-3.5 w-3.5 text-green-600" />
        <span>已记录</span>
      </div>
    )
  }

  return (
    <div className="flex flex-wrap items-center gap-1 py-1">
      {RELEVANCE_ACTIONS.map(({ value, label, Icon, aria, hoverClass }) => (
        <button
          key={value}
          type="button"
          onClick={() => handleQuick(value)}
          disabled={submitting}
          aria-label={aria}
          className={`
            inline-flex items-center gap-1 px-2 py-1 rounded-md text-xs
            text-muted-foreground transition-colors
            disabled:opacity-50 disabled:cursor-not-allowed
            ${hoverClass}
          `}
        >
          <Icon className="h-3.5 w-3.5" />
          <span>{label}</span>
        </button>
      ))}

      <span className="ml-2 inline-flex items-center gap-1 text-xs text-muted-foreground/70">
        <Gauge className="h-3.5 w-3.5" />
        质量
        {/* 未选时不造假数据: 后端要求必填, 提交时按相关性计, 明示出来让数据可解释 */}
        {quality == null && <span className="opacity-70">(未评, 按相关性计)</span>}
      </span>
      {QUALITY_ACTIONS.map(({ value, label }) => (
        <button
          key={value}
          type="button"
          onClick={() => setQuality(value)}
          disabled={submitting}
          aria-pressed={quality === value}
          aria-label={`质量${label}`}
          className={`
            px-2 py-1 rounded-md text-xs transition-colors
            disabled:opacity-50 disabled:cursor-not-allowed
            ${
              quality === value
                ? 'bg-slate-200 text-slate-900 dark:bg-slate-700 dark:text-slate-100'
                : 'text-muted-foreground hover:bg-slate-100 dark:hover:bg-slate-800'
            }
          `}
        >
          {label}
        </button>
      ))}

      <button
        type="button"
        onClick={() => setShowNotes(v => !v)}
        className="ml-1 px-1.5 py-1 text-xs text-muted-foreground/70 underline-offset-2 hover:underline"
        aria-expanded={showNotes}
      >
        {showNotes ? '收起' : '备注'}
      </button>

      {showNotes && (
        <div className="w-full mt-1 flex items-start gap-2">
          <Textarea
            placeholder="想补充几句?(选上面的评分按钮提交)"
            value={notes}
            onChange={e => setNotes(e.target.value)}
            rows={2}
            className="text-xs flex-1"
          />
        </div>
      )}
    </div>
  )
}
