import { Badge } from '@/components/ui/badge'

interface QualityBadgeProps {
  score: number
  /**
   * 域内百分位 (0-100, 越高越好)。提供时档位按域内相对位置判定，
   * 分数改展示为"前 X%"；缺省时回退到绝对分刻度。
   */
  percentile?: number | null
  showLabel?: boolean
  showScore?: boolean
}

/**
 * 质量档位。分数刻度统一后各域绝对分差异很大（政策域中位 0.45），
 * 固定阈值会把整域打成"较差"。有百分位时按域内相对位置判定：
 * ≥90 优秀 / ≥80 良好 / ≥60 中等 / ≥40 一般 / 其余 较差。
 * 标签与展示数字取同一刻度（先四舍五入再判档），避免"一般 (0.60)"
 * 式的标签与数字互相打架。
 */
export function QualityBadge({
  score,
  percentile,
  showLabel = true,
  showScore = true,
}: QualityBadgeProps) {
  const rounded = Math.round(score * 100) / 100
  const hasPct = typeof percentile === 'number' && Number.isFinite(percentile)
  const grade = hasPct ? (percentile as number) / 100 : rounded

  const getVariant = () => {
    if (grade >= 0.8) return 'default'
    if (grade >= 0.6) return 'secondary'
    if (grade >= 0.4) return 'outline'
    return 'destructive'
  }

  const getLabel = () => {
    if (grade >= 0.9) return '优秀'
    if (grade >= 0.8) return '良好'
    if (grade >= 0.6) return '中等'
    if (grade >= 0.4) return '一般'
    return '较差'
  }

  const getColor = () => {
    if (grade >= 0.8) return 'text-green-600'
    if (grade >= 0.6) return 'text-blue-600'
    if (grade >= 0.4) return 'text-yellow-600'
    return 'text-red-600'
  }

  return (
    <Badge variant={getVariant()} className="gap-1">
      {showLabel && <span>{getLabel()}</span>}
      {showScore &&
        (hasPct ? (
          <span className={getColor()}>前 {Math.max(1, Math.round(100 - (percentile as number)))}%</span>
        ) : (
          <span className={getColor()}>
            ({rounded.toFixed(2)})
          </span>
        ))}
    </Badge>
  )
}
