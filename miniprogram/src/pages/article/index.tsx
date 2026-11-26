import { useEffect, useMemo, useState } from 'react'
import { Button, Image, Text, Textarea, View } from '@tarojs/components'
import Taro, { useRouter, useShareAppMessage } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { isFavorited, toggleFavorite as toggleLocalFavorite } from '../../services/favorites'
import { errorMessage } from '../../services/request'
import type { Article } from '../../types/api'
import { articleParagraphs, decodeEntities, estimatedReadingMinutes, extractImageUrls, getArticleScore, isChineseArticle, mergeImagesIntoParagraphs } from '../../utils/article'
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
  const [contentZh, setContentZh] = useState<string | null>(null)
  const [translating, setTranslating] = useState(false)
  const [showZh, setShowZh] = useState(true)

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
      setContentZh(detail.content_zh || null)
      setShowZh(true)
      setFavorited(isFavorited(articleId))
      Taro.setNavigationBarTitle({ title: detail.domain?.name || detail.domain_name || '文章详情' })
      void api.interests.trackArticle(articleId).catch(() => undefined)
      // 自动翻译: 只对非中文正文触发 (服务端缓存 content_zh, 仅首次付费)。
      // 中文文章不翻 —— 翻了既花钱, 又会把原文换成模型改写过的版本。
      if (!detail.content_zh && !isChineseArticle(detail)) {
        void translateContent()
      }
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
    title: article?.title || '秒知零一精选',
    path: `/pages/article/index?id=${articleId}`
  }))

  const paragraphs = useMemo(() => articleParagraphs(article?.content), [article?.content])
  const zhParagraphs = useMemo(() => articleParagraphs(contentZh), [contentZh])
  // 译文/原文的纯文本视图都剥掉了 HTML (<img> 丢失) —— 从原文快照抽图回插
  const originalImages = useMemo(() => extractImageUrls(article?.content), [article?.content])
  const zhBlocks = useMemo(() => mergeImagesIntoParagraphs(zhParagraphs, originalImages), [zhParagraphs, originalImages])
  const originalBlocks = useMemo(() => mergeImagesIntoParagraphs(paragraphs, originalImages), [paragraphs, originalImages])
  const needsTranslate = !!(article && !isChineseArticle(article)) && (article.content_zh === undefined || article.content_zh === null) && paragraphs.length > 0

  /** 按需正文翻译: 首次调 LLM (服务端缓存), 之后打开秒出。load 后立即调用, 不依赖 article state */
  async function translateContent(manual = false) {
    if (translating) return
    setTranslating(true)
    try {
      const result = await api.content.translateContent(articleId)
      if (result.skipped === 'moderated') {
        // 两家提供商都拒绝 (内容风控) —— 服务端已标记, 不会重复打 LLM
        Taro.showToast({ title: '正文触发内容风控，暂不支持翻译', icon: 'none', duration: 3000 })
        return
      }
      if (result.skipped === 'zh' || !result.content_zh) {
        // 服务端判定是中文正文, 不需要也不应该翻译
        return
      }
      setContentZh(result.content_zh)
      setShowZh(true)
      Taro.showToast({ title: result.cached ? '已加载缓存译文' : '翻译完成', icon: 'none', duration: 1500 })
    } catch (cause) {
      // 自动翻译失败保持静默: 用户仍可读原文, 按钮保留手动重试入口;
      // 手动点击失败必须给反馈 —— 之前静默吞掉, 用户看起来就是「按钮没反应」
      console.warn('[article] translate failed:', errorMessage(cause))
      if (manual) {
        Taro.showToast({ title: errorMessage(cause) || '翻译失败，请稍后重试', icon: 'none', duration: 3000 })
      }
    } finally {
      setTranslating(false)
    }
  }

  async function toggleFavorite() {
    if (!article || favoriteLoading) return
    setFavoriteLoading(true)
    try {
      const result = toggleLocalFavorite({
        id: articleId,
        title: article.title,
        domainName: article.domain?.name ?? article.domain_name ?? null
      })
      setFavorited(result.favorited)
      Taro.showToast({ title: result.favorited ? '已加入本机收藏' : '已取消收藏', icon: result.favorited ? 'success' : 'none' })
    } catch {
      Taro.showToast({ title: '收藏操作失败，请检查本机存储空间', icon: 'none' })
    } finally {
      setFavoriteLoading(false)
    }
  }

  function openFeedback() {
    setFeedbackOpen(true)
    Taro.nextTick(() => {
      void Taro.pageScrollTo({ selector: '.article-feedback', duration: 200 })
    })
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
              {(article.domain?.name || article.domain_name) && <Text className='eyebrow'>{decodeEntities(article.domain?.name || article.domain_name || '')}</Text>}
              <Text className='article-detail-title'>{decodeEntities(article.title || '')}</Text>
              {article.translated && article.title_original && (
                <Text className='article-detail-original'>{decodeEntities(article.title_original)}</Text>
              )}
              <View className='article-detail-meta'>
                {(article.source?.name || article.source_name) && <Text className='article-detail-source'>{decodeEntities(article.source?.name || article.source_name || '')}</Text>}
                {article.author && <Text>作者：{decodeEntities(article.author)}</Text>}
                {time?.absolute && <Text>{time.label}于 {time.absolute}</Text>}
                {readingMinutes && <Text>约 {readingMinutes} 分钟读完</Text>}
              </View>
              <View className='article-detail-actions'>
                <Button className='button button-ghost' hoverClass='button-hover' onClick={() => openOriginal(article.url)}>查看原文</Button>
                <Button className='button button-ghost' hoverClass='button-hover' onClick={openFeedback}>评价内容</Button>
              </View>
            </View>

            {article.has_policy_fields && (
              <View className='article-policy-panel card'>
                <Text className='article-panel-title'>政策信息</Text>
                {article.doc_issuing_authority && <Text className='article-policy-item'>发文机关：{article.doc_issuing_authority}</Text>}
                {article.doc_region && <Text className='article-policy-item'>适用地区：{article.doc_region}</Text>}
                {article.doc_number && <Text className='article-policy-item'>文号：{article.doc_number}</Text>}
                {article.doc_type && <Text className='article-policy-item'>文种：{article.doc_type}</Text>}
                {article.doc_effective_date && <Text className='article-policy-item'>生效日期：{article.doc_effective_date}</Text>}
              </View>
            )}

            {feedbackOpen && (
              <View className='article-feedback card'>
                <View className='article-panel-heading'>
                  <Text className='article-panel-title'>这篇内容怎么样？</Text>
                  <Text className='article-feedback-close' onClick={() => setFeedbackOpen(false)}>收起</Text>
                </View>
                <Text className='article-feedback-label'>相关性：与你的关注领域是否匹配</Text>
                <View className='article-rating-row'>
                  {RATINGS.map((rating) => (
                    <Button key={rating.value} aria-pressed={relevance === rating.value} className={`button button-ghost ${relevance === rating.value ? 'article-rating-active' : ''}`} onClick={() => setRelevance(rating.value)}>{rating.label}</Button>
                  ))}
                </View>
                <Text className='article-feedback-label'>质量：内容本身是否准确、有深度</Text>
                <View className='article-rating-row'>
                  {RATINGS.map((rating) => (
                    <Button key={rating.value} aria-pressed={quality === rating.value} className={`button button-ghost ${quality === rating.value ? 'article-rating-active' : ''}`} onClick={() => setQuality(rating.value)}>{rating.label}</Button>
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
                <Text className='article-feedback-count'>{notes.length} / 500</Text>
                <Button className='button button-primary button-block' loading={feedbackLoading} disabled={feedbackLoading} onClick={submitFeedback}>提交反馈</Button>
              </View>
            )}
            {feedbackMessage && <View className='notice'>{feedbackMessage}</View>}

            <View className='article-content card'>
              {(needsTranslate || contentZh) && (
                <Button
                  className='button button-secondary button-block article-translate'
                  loading={translating}
                  disabled={translating}
                  hoverClass='button-hover'
                  onClick={() => (contentZh ? setShowZh(!showZh) : void translateContent(true))}
                >
                  {contentZh
                    ? (showZh ? '阅读原文' : '阅读中文翻译')
                    : '✨ 翻译成中文'}
                </Button>
              )}
              {contentZh && showZh && zhParagraphs.length > 0 ? (
                zhBlocks.map((block, index) =>
                  block.kind === 'img' ? (
                    <Image
                      className='article-image'
                      key={`zh-img-${index}`}
                      src={block.value}
                      mode='widthFix'
                      lazyLoad
                    />
                  ) : (
                    <Text className='article-paragraph' key={`zh-${index}-${block.value.slice(0, 16)}`}>{block.value}</Text>
                  )
                )
              ) : originalBlocks.length > 0 ? (
                originalBlocks.map((block, index) =>
                  block.kind === 'img' ? (
                    <Image
                      className='article-image'
                      key={`orig-img-${index}`}
                      src={block.value}
                      mode='widthFix'
                      lazyLoad
                    />
                  ) : (
                    <Text className='article-paragraph' key={`${index}-${block.value.slice(0, 16)}`}>{block.value}</Text>
                  )
                )
              ) : article.excerpt ? (
                <Text className='article-paragraph'>{article.excerpt}</Text>
              ) : (
                <StateView empty emptyTitle='暂未采集到正文' emptyDescription='可打开原文链接阅读完整内容。' actionText='打开原文' onAction={() => openOriginal(article.url)} />
              )}
              {article.url && (
                <View className='article-source-footer'>
                  <Text>内容来自原始信源，版权归原作者所有。</Text>
                  <Button className='button button-secondary button-block' hoverClass='button-hover' onClick={() => openOriginal(article.url)}>访问原文</Button>
                </View>
              )}
            </View>

            {(score !== null || article.p1_relevance_score != null || article.p1_timeliness_score != null || article.p1_importance_score != null) && (
              <View className='article-score-panel card'>
                <View className='article-panel-heading'>
                  <Text className='article-panel-title'>质量评分</Text>
                  <Text className='article-panel-note'>辅助阅读参考</Text>
                </View>
                <View className='article-metrics'>
                  <ScoreMetric label='综合分' value={score} />
                  <ScoreMetric label='相关性' value={article.p1_relevance_score} />
                  <ScoreMetric label='时效性' value={article.p1_timeliness_score} />
                  <ScoreMetric label='重要性' value={article.p1_importance_score} />
                  {/* p2_citation/p2_cross_link 是 deprecated 别名, 实际存的是 LLM 深度/独特性分 */}
                  <ScoreMetric label='深度' value={article.p2_depth_score ?? article.p2_citation_score} />
                  <ScoreMetric label='独特性' value={article.p2_uniqueness_score ?? article.p2_cross_link_score} />
                </View>
              </View>
            )}
          </>
        )}
      </View>

      {article && !loading && !error && (
        <View className='fixed-actions'>
          <Button className={`button button-secondary ${favorited ? 'article-favorite-active' : ''}`} aria-pressed={favorited} loading={favoriteLoading} onClick={toggleFavorite}>{favorited ? '已收藏' : '收藏'}</Button>
          <Button className='button button-secondary' hoverClass='button-hover' onClick={openFeedback}>评价</Button>
          <Button className='button button-primary' hoverClass='button-hover' openType='share'>分享</Button>
        </View>
      )}
    </View>
  )
}
