import { Text, View } from '@tarojs/components'
import type { Article } from '../../types/api'
import { articleTime } from '../../utils/date'
import { getArticleId, getArticleRank, getArticleScore, getArticleSummary } from '../../utils/article'
import { openArticle } from '../../utils/navigation'
import './index.css'

interface Props {
  article: Article
  showRank?: boolean
}

function scoreLabel(score: number): string {
  if (score >= 0.9) return '优秀'
  if (score >= 0.8) return '良好'
  if (score >= 0.6) return '中等'
  if (score >= 0.4) return '一般'
  return '较差'
}

function scoreTone(score: number): string {
  if (score >= 0.8) return 'good'
  if (score >= 0.6) return 'medium'
  if (score >= 0.4) return 'fair'
  return 'low'
}

export default function ArticleCard({ article, showRank = false }: Props) {
  const id = getArticleId(article)
  const score = getArticleScore(article)
  const rank = getArticleRank(article)
  const summary = getArticleSummary(article)
  const time = articleTime(article)
  const source = article.source_name || article.source?.name

  return (
    <View className='article-card card' hoverClass='article-card-hover' aria-label={`阅读文章：${article.title}`} onClick={() => openArticle(id)}>
      {showRank && rank !== null && (
        <View className={`article-rank ${rank <= 3 ? 'article-rank-top' : ''}`}>
          <Text>{rank}</Text>
        </View>
      )}
      <View className='article-body'>
        <Text className='article-title'>{article.title}</Text>
        {article.translated && article.title_original && (
          <Text className='article-original'>原文：{article.title_original}</Text>
        )}
        <View className='article-meta'>
          {source && <Text className='article-source'>{source}</Text>}
          {source && time.relative && <Text className='article-meta-divider'>·</Text>}
          {time.relative && (
            <Text className={`article-time article-time-${time.freshness}`}>
              {time.relative}
            </Text>
          )}
          {score !== null && (
            <Text className={`article-score article-score-${scoreTone(score)}`}>
              {scoreLabel(score)} {score.toFixed(2)}
            </Text>
          )}
          {article.is_top20 && !showRank && <Text className='article-top20'>Top20</Text>}
        </View>
        {article.has_policy_fields && (
          <View className='article-policy'>
            {article.doc_type && <Text className='article-policy-tag'>{article.doc_type}</Text>}
            {article.doc_region && <Text className='article-policy-tag'>{article.doc_region}</Text>}
            {article.doc_issuing_authority && <Text className='article-policy-tag'>{article.doc_issuing_authority}</Text>}
            {article.doc_number && <Text className='article-policy-number'>{article.doc_number}</Text>}
          </View>
        )}
        {article.p2_reasoning && (
          <View className='article-reason'>
            <Text className='article-reason-text'>💡 {article.p2_reasoning}</Text>
          </View>
        )}
        {summary && <Text className='article-summary'>{summary}</Text>}
        <View className='article-footer'>
          {article.domain_name && <Text className='article-domain'>{article.domain_name}</Text>}
          <Text className='article-read'>阅读全文 ›</Text>
        </View>
      </View>
    </View>
  )
}
