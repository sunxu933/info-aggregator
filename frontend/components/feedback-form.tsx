'use client'

import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { CheckCircle2 } from 'lucide-react'

interface FeedbackFormProps {
  articleId?: number
  onSubmit?: (feedback: { relevance_score: number; notes?: string }) => void
}

export function FeedbackForm({ articleId, onSubmit }: FeedbackFormProps) {
  const [score, setScore] = useState(0)
  const [notes, setNotes] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  const scores = [
    { value: 1, label: '差', color: 'bg-red-500 hover:bg-red-600' },
    { value: 2, label: '较差', color: 'bg-orange-500 hover:bg-orange-600' },
    { value: 3, label: '一般', color: 'bg-yellow-500 hover:bg-yellow-600' },
    { value: 4, label: '良好', color: 'bg-blue-500 hover:bg-blue-600' },
    { value: 5, label: '优秀', color: 'bg-green-500 hover:bg-green-600' },
  ]

  const handleSubmit = async () => {
    if (score === 0) return

    setSubmitting(true)
    try {
      if (onSubmit) {
        await onSubmit({ relevance_score: score, notes: notes || undefined })
      }
      setSubmitted(true)
      // 重置表单
      setTimeout(() => {
        setSubmitted(false)
        setScore(0)
        setNotes('')
      }, 3000)
    } catch (error) {
      console.error('提交反馈失败:', error)
    } finally {
      setSubmitting(false)
    }
  }

  if (submitted) {
    return (
      <div className="flex items-center gap-2 text-green-600 py-2">
        <CheckCircle2 className="h-4 w-4" />
        <span className="text-sm">感谢您的反馈！</span>
      </div>
    )
  }

  return (
    <Card className="mt-4">
      <CardHeader className="pb-3">
        <CardTitle className="text-sm">评分反馈</CardTitle>
        <CardDescription className="text-xs">
          请对这篇文章的质量进行评分
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex gap-2">
          {scores.map((s) => (
            <button
              key={s.value}
              onClick={() => setScore(s.value)}
              className={`
                flex-1 py-2 px-3 rounded-lg text-sm font-medium transition-colors
                ${score === s.value
                  ? `${s.color} text-white`
                  : 'bg-muted text-muted-foreground hover:bg-muted/80'
                }
              `}
            >
              {s.label}
            </button>
          ))}
        </div>

        <Textarea
          placeholder="可选：填写您的意见或建议..."
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          rows={2}
          className="text-sm"
        />

        <Button
          onClick={handleSubmit}
          disabled={score === 0 || submitting}
          size="sm"
          className="w-full"
        >
          {submitting ? '提交中...' : '提交反馈'}
        </Button>
      </CardContent>
    </Card>
  )
}
