'use client'

import { cn } from '@/lib/utils'

interface DomainFilterProps {
  domains: Array<{ id: number; name: string }>
  /** 当前选中领域 ID；null 表示"全部领域" */
  value: number | null
  onChange: (domainId: number | null) => void
  className?: string
}

/**
 * 领域筛选 chips：用于内容流、Top20、搜索等页面。
 * 始终包含一个"全部领域"选项。
 */
export function DomainFilter({ domains, value, onChange, className }: DomainFilterProps) {
  return (
    <div className={cn('flex flex-wrap gap-2', className)}>
      <button
        type="button"
        onClick={() => onChange(null)}
        className={cn(
          'rounded-full border px-3 py-1 text-xs transition-colors',
          value === null
            ? 'border-primary bg-primary text-primary-foreground'
            : 'border-border bg-background text-muted-foreground hover:bg-accent',
        )}
      >
        全部领域
      </button>
      {domains.map((domain) => (
        <button
          key={domain.id}
          type="button"
          onClick={() => onChange(domain.id)}
          className={cn(
            'rounded-full border px-3 py-1 text-xs transition-colors',
            value === domain.id
              ? 'border-primary bg-primary text-primary-foreground'
              : 'border-border bg-background text-muted-foreground hover:bg-accent',
          )}
        >
          {domain.name}
        </button>
      ))}
    </div>
  )
}
