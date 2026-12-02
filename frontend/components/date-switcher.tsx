'use client'

import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Button } from '@/components/ui/button'

interface DateSwitcherProps {
  /** YYYY-MM-DD */
  value: string
  onChange: (date: string) => void
}

function shiftDate(dateStr: string, days: number): string {
  const d = new Date(`${dateStr}T00:00:00`)
  if (Number.isNaN(d.getTime())) {
    return dateStr
  }
  d.setDate(d.getDate() + days)
  // 用本地日期拼接，避免 toISOString() 转 UTC 导致日期偏移一天
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

/** 前一天 / 日期选择 / 后一天 切换组件 */
export function DateSwitcher({ value, onChange }: DateSwitcherProps) {
  return (
    <div className="flex items-center gap-2" data-testid="date-switcher">
      <Button
        variant="outline"
        size="icon"
        className="h-8 w-8"
        aria-label="前一天"
        onClick={() => onChange(shiftDate(value, -1))}
      >
        <ChevronLeft className="h-4 w-4" />
      </Button>
      <input
        type="date"
        value={value}
        onChange={(e) => {
          if (e.target.value) {
            onChange(e.target.value)
          }
        }}
        className="rounded-md border border-border bg-background px-2 py-1 text-sm"
        aria-label="榜单截止日"
      />
      <Button
        variant="outline"
        size="icon"
        className="h-8 w-8"
        aria-label="后一天"
        onClick={() => onChange(shiftDate(value, 1))}
      >
        <ChevronRight className="h-4 w-4" />
      </Button>
    </div>
  )
}
