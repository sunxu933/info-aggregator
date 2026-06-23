import { Badge } from '@/components/ui/badge'

interface QualityBadgeProps {
  score: number
  showLabel?: boolean
  showScore?: boolean
}

export function QualityBadge({ score, showLabel = true, showScore = true }: QualityBadgeProps) {
  const getVariant = () => {
    if (score >= 0.8) return 'default'
    if (score >= 0.6) return 'secondary'
    if (score >= 0.4) return 'outline'
    return 'destructive'
  }

  const getLabel = () => {
    if (score >= 0.9) return '优秀'
    if (score >= 0.8) return '良好'
    if (score >= 0.6) return '中等'
    if (score >= 0.4) return '一般'
    return '较差'
  }

  const getColor = () => {
    if (score >= 0.8) return 'text-green-600'
    if (score >= 0.6) return 'text-blue-600'
    if (score >= 0.4) return 'text-yellow-600'
    return 'text-red-600'
  }

  return (
    <Badge variant={getVariant()} className="gap-1">
      {showLabel && <span>{getLabel()}</span>}
      {showScore && (
        <span className={getColor()}>
          ({score.toFixed(2)})
        </span>
      )}
    </Badge>
  )
}
