import { useEffect, useMemo, useState } from 'react'
import { Button, Text, Textarea, View } from '@tarojs/components'
import Taro, { useRouter, useShareAppMessage } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { isFavorited, toggleFavorite as toggleLocalFavorite } from '../../services/favorites'
import { errorMessage } from '../../services/request'
import type { Article } from '../../types/api'
import { articleParagraphs, estimatedReadingMinutes, getArticleScore } from '../../utils/article'
import { articleTime, formatAbsolute } from '../../utils/date'
import { openOriginal } from '../../utils/navigation'
import './index.css'

const RATINGS = [
  { value: 1, label: '差' },
  { value: 3, label: '一般' },
  { value: 5, label: '好' }
]

function ScoreMetric({ label, value }: { label: string; value?: number | null }) {
  if (typeof value !== 'number') return null
  return (
    <View className='article-metric'>
      <Text className='article-metric-label'>{label}</Text>
      <Text className='article-metric-value'>{value.toFixed(2)}</Text>
    </View>
  )
}

export default function ArticlePage() {
  const router = useRouter()
  const articleId = Number(router.params.id)
  const [article, setArticle] = useState<Article | null>(null)
  const [favorited, setFavorited] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [favoriteLoading, setFavoriteLoading] = useState(false)
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const [relevance, setRelevance] = useState<number | null>(null)
  const [quality, setQuality] = useState<number | null>(null)
  const [notes, setNotes] = useState('')
  const [feedbackLoading, setFeedbackLoading] = useState(false)
  const [feedbackMessage, setFeedbackMessage] = useState('')

  async function load() {
    if (!Number.isInteger(articleId) || articleId <= 0) {
      setError('文章 ID 不正确')
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      await ensureSession()
      const detail = await api.content.detail(articleId)
      setArticle(detail)
      setFavorited(isFavorited(articleId))
      Taro.setNavigationBarTitle({ title: detail.domain?.name || '文章详情' })
      void api.interests.trackArticle(articleId).catch(() => undefined)
    } catch (cause) {
      if (process.env.NODE_ENV !== 'production') {
        console.error('[article] load failed:', cause instanceof Error ? cause.stack : JSON.stringify(cause))
      }
      if (!Taro.getStorageSync('info-aggregator.access-token')) redirectToLogin()
      else setError(errorMessage(cause))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
    // The route id is immutable for this page instance.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [articleId])

  useShareAppMessage(() => ({
    title: article?.title || '智能资讯精选',
    path: `/pages/article/index?id=${articleId}`
  }))

  const paragraphs = useMemo(() => articleParagraphs(article?.content), [article?.content])

  async function toggleFavorite() {
    if (!article || favoriteLoading) return
    setFavoriteLoading(true)
    try {
      const result = toggleLocalFavorite({
        id: articleId,
        title: article.title,
        domainName: article.domain?.name ?? null
      })
      setFavorited(result.favorited)
      Taro.showToast({ title: result.favorited ? '已收藏' : '已取消收藏', icon: result.favorited ? 'success' : 'none' })
    } finally {
      setFavoriteLoading(false)
    }
  }

  async function submitFeedback() {
    if (!relevance || !quality) {
      Taro.showToast({ title: '请分别选择相关性和质量评分', icon: 'none' })
      return
    }
    setFeedbackLoading(true)
    setFeedbackMessage('')
    try {
      const result = await api.feedback.submit(articleId, relevance, quality, notes.trim())
      setFeedbackMessage(result.hidden_from_top20 ? '反馈已记录，该文章已从 Top20 隐藏' : '反馈已记录，感谢你的判断')
      setFeedbackOpen(false)
    } catch (cause) {
      setFeedbackMessage(errorMessage(cause))
    } finally {
      setFeedbackLoading(false)
    }
  }

  const score = article ? getArticleScore(article) : null
  const time = article ? articleTime(article) : null
  const readingMinutes = article ? estimatedReadingMinutes(article) : null

  return (
    <View className='page page-no-tab'>
      <View className='container'>
        {loading ? (
          <StateView loading />
        ) : error || !article ? (
          <StateView error={error || '文章不存在'} onRetry={load} />
        ) : (
          <>
            <View className='article-detail-header'>
              {article.domain?.name && <Text className='eyebrow'>{article.domain.name}</Text>}
              <Text className='article-detail-title'>{article.title}</Text>
              {article.translated && article.title_original && (
                <Text className='article-detail-original'>{article.title_original}</Text>
              )}
              <View className='article-detail-meta'>
                {article.source?.name && <Text>{article.source.name}</Text>}
                {article.author && <Text>作者：{article.author}</Text>}
                {time?.absolute && <Text>{time.label}于 {time.absolute}</Text>}
                {readingMinutes && <Text>约 {readingMinutes} 分钟</Text>}
              </View>
              <View className='article-detail-actions'>
                <Button className='button button-ghost' onClick={() => openOriginal(article.url)}>查看原文</Button>
                <Button className='button button-ghost' onClick={() => setFeedbackOpen((value) => !value)}>评价内容</Button>
              </View>
            </View>

            {article.has_policy_fields && (
              <View className='article-policy-panel card'>
                <Text className='article-panel-title'>政策信息</Text>
                {article.doc_issuing_authority && <Text>发文机关：{article.doc_issuing_authority}</Text>}
                {article.doc_region && <Text>适用地区：{article.doc_region}</Text>}
                {article.doc_number && <Text>文号：{article.doc_number}</Text>}
                {article.doc_type && <Text>文种：{article.doc_type}</Text>}
                {article.doc_effective_date && <Text>生效日期：{article.doc_effective_date}</Text>}
              </View>
            )}

            {feedbackOpen && (
              <View className='article-feedback card'>
                <Text className='article-panel-title'>这篇内容怎么样？</Text>
                <Text className='article-feedback-label'>相关性：与你的关注领域是否匹配</Text>
                <View className='article-rating-row'>
                  {RATINGS.map((rating) => (
                    <Button key={rating.value} className={`button button-ghost ${relevance === rating.value ? 'article-rating-active' : ''}`} onClick={() => setRelevance(rating.value)}>{rating.label}</Button>
                  ))}
                </View>
                <Text className='article-feedback-label'>质量：内容本身是否准确、有深度</Text>
                <View className='article-rating-row'>
                  {RATINGS.map((rating) => (
                    <Button key={rating.value} className={`button button-ghost ${quality === rating.value ? 'article-rating-active' : ''}`} onClick={() => setQuality(rating.value)}>{rating.label}</Button>
                  ))}
                </View>
                <Textarea
                  className='article-feedback-notes'
                  value={notes}
                  maxlength={500}
                  placeholder='补充说明（可选）'
                  placeholderClass='input-placeholder'
                  onInput={(event) => setNotes(event.detail.value)}
                />
                <Button className='button button-primary button-block' loading={feedbackLoading} onClick={submitFeedback}>提交反馈</Button>
              </View>
            )}
            {feedbackMessage && <View className='notice'>{feedbackMessage}</View>}

            {(score !== null || article.p1_relevance_score != null || article.p1_timeliness_score != null || article.p1_importance_score != null) && (
              <View className='article-score-panel card'>
                <Text className='article-panel-title'>质量评分</Text>
                <View className='article-metrics'>
                  <ScoreMetric label='综合分' value={score} />
                  <ScoreMetric label='相关性' value={article.p1_relevance_score} />
                  <ScoreMetric label='时效性' value={article.p1_timeliness_score} />
                  <ScoreMetric label='重要性' value={article.p1_importance_score} />
                  <ScoreMetric label='引用质量' value={article.p2_citation_score} />
                  <ScoreMetric label='跨源链接' value={article.p2_cross_link_score} />
                </View>
              </View>
            )}

            <View className='article-content card'>
              {paragraphs.length > 0 ? (
                paragraphs.map((paragraph, index) => <Text className='article-paragraph' key={`${index}-${paragraph.slice(0, 16)}`}>{paragraph}</Text>)
              ) : article.excerpt ? (
                <Text className='article-paragraph'>{article.excerpt}</Text>
              ) : (
                <StateView empty emptyTitle='暂未采集到正文' emptyDescription='可打开原文链接阅读完整内容。' actionText='打开原文' onAction={() => openOriginal(article.url)} />
              )}
              {article.url && (
                <View className='article-source-footer'>
                  <Text>内容来自原始信源，版权归原作者所有。</Text>
                  <Button className='button button-secondary' onClick={() => openOriginal(article.url)}>访问原文</Button>
                </View>
              )}
            </View>
          </>
        )}
      </View>

      {article && !loading && !error && (
        <View className='fixed-actions'>
          <Button className='button button-secondary' loading={favoriteLoading} onClick={toggleFavorite}>{favorited ? '已收藏' : '收藏'}</Button>
          <Button className='button button-secondary' onClick={() => setFeedbackOpen(true)}>评价</Button>
          <Button className='button button-primary' openType='share'>分享</Button>
        </View>
      )}
    </View>
  )
}
