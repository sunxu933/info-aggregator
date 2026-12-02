'use client'

/**
 * 站内文章详情页: 展示抓取时本地保存的正文快照;
 * 非中文正文打开时自动翻译成中文 (LLM, 服务端缓存 content_zh, 重复打开零成本)。
 * 原网站通过「阅读原文」作为辅助入口, 不再是主路径。
 */
import { use, useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { ArrowLeft, ExternalLink, Languages } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { apiClient, apiErrorMessage } from '@/lib/api'
import { useAuth } from '@/lib/auth-context'
import { QualityBadge } from '@/components/quality-badge'
import { FeedbackForm } from '@/components/feedback-form'
import { useToast } from '@/components/ui/use-toast'
import { useQueryClient } from '@tanstack/react-query'
import { invalidateReaderLists } from '@/lib/query-keys'
import { sanitizeRichHtml } from '@/lib/sanitize'

type Detail = {
  id: number
  title: string
  title_zh?: string | null
  url: string
  content?: string | null
  content_zh?: string | null
  excerpt?: string | null
  author?: string | null
  language?: string | null
  source?: { id: number; name: string; url: string } | null
  source_name?: string
  domain?: { id: number; name: string } | null
  domain_name?: string
  domain_id?: number | null
  published_at?: string | null
  fetched_at?: string | null
  published_at_estimated?: boolean
  final_rank_score?: number | null
  final_rank_percentile?: number | null
  /** LLM 精排推荐理由 (列表接口同名字段是 p2_reasoning) */
  p2_reasoning?: string | null
  is_top20?: boolean
  word_count?: number | null
  title_original?: string | null
  translated?: boolean
  doc_type?: string | null
  doc_region?: string | null
  doc_number?: string | null
  doc_issuing_authority?: string | null
  doc_effective_date?: string | null
  has_policy_fields?: boolean
}

function bodyText(html?: string | null): string {
  return (html || '').replace(/<script[\s\S]*?<\/script>/gi, ' ').replace(/<style[\s\S]*?<\/style>/gi, ' ').replace(/<[^>]+>/g, ' ')
}

function isMostlyChinese(text: string): boolean {
  const sample = text.slice(0, 2000).replace(/\s+/g, '')
  if (sample.length < 20) return false
  const chinese = sample.match(/[\u4e00-\u9fff]/g)?.length ?? 0
  return chinese / sample.length >= 0.3
}

function articleBodyIsChinese(detail: Pick<Detail, 'language' | 'content'>): boolean {
  const text = bodyText(detail.content)
  if (detail.language === 'zh') return true
  if (detail.language && detail.language !== 'zh') return isMostlyChinese(text)
  return isMostlyChinese(text)
}

/** 剥 HTML 标签为纯文本段落 (正文快照存的是 HTML) */
function htmlToParagraphs(html?: string | null): string[] {
  if (!html) return []
  const text = html
    .replace(/<script[\s\S]*?<\/script>/gi, '')
    .replace(/<style[\s\S]*?<\/style>/gi, '')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|div|li|h[1-6]|tr)>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/\n{2,}/g, '\n')
    .trim()
  return text.split('\n').filter((line) => line.trim().length > 0)
}

/** 正文快照是否为带格式 HTML (含图片/标题/表格等标记) */
function isHtmlContent(content?: string | null): boolean {
  if (!content) return false
  return /<(img|figure|h[1-3]|table|ul|ol|strong|em|blockquote)\b/i.test(content)
}

/** 按出现顺序抽取正文快照里的外链图片 */
function extractImageUrls(html?: string | null): string[] {
  if (!html) return []
  const urls: string[] = []
  const re = /<img\b[^>]*?src\s*=\s*(["'])([^"']+)\1[^>]*>/gi
  let m: RegExpExecArray | null
  while ((m = re.exec(html)) !== null) {
    if (/^https?:\/\//i.test(m[2]) && !urls.includes(m[2])) urls.push(m[2])
  }
  return urls
}

type ZhBlock = { kind: 'text'; value: string } | { kind: 'img'; value: string }

const CAPTION_RE = /^\s*(图片|照片|图像|配图|图片来源|图片说明|图[:：]|Image|Photo|Fig)/i

/**
 * 译文是纯文本 (翻译时剥掉了 HTML, <img> 丢失) —— 把原文快照里的图片
 * 回插到译文中: 译文里"图片：…"这类说明段落上方插对应图片 (原文里图总是
 * 紧挨着说明文字), 剩余图片均匀铺在段落之间。对已缓存的旧译文同样生效,
 * 不需要重新翻译。
 */
function mergeImagesIntoZh(paragraphs: string[], images: string[]): ZhBlock[] {
  const blocks: ZhBlock[] = paragraphs.map((p) => ({ kind: 'text', value: p }))
  if (images.length === 0) return blocks

  let imgIdx = 0
  // 先按锚点插: 说明段落上方
  for (let i = 0; i < blocks.length && imgIdx < images.length; i++) {
    if (blocks[i].kind === 'text' && CAPTION_RE.test(blocks[i].value)) {
      blocks.splice(i, 0, { kind: 'img', value: images[imgIdx++] })
      i++ // 跳过刚插入的 img
    }
  }
  // 剩余图片均匀铺: 分 (剩余+1) 段, 每段边界后插一张
  const leftover = images.length - imgIdx
  if (leftover > 0) {
    const step = Math.max(1, Math.floor(blocks.length / (leftover + 1)))
    for (let k = leftover; k >= 1; k--) {
      const pos = Math.min(blocks.length, step * k)
      blocks.splice(pos, 0, { kind: 'img', value: images[imgIdx++] })
    }
  }
  return blocks
}

function formatDate(value?: string | null, estimated?: boolean): string {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  const p = (n: number) => String(n).padStart(2, '0')
  const s = `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
  return `${estimated ? '收录于' : '发布于'} ${s}`
}

/**
 * 详情页的反馈区: 此前反馈入口只在 Top20 榜单 —— 相关性/质量信号因此
 * 只覆盖上榜文章。详情页是读完内容的地方, 反馈最有信息量。
 */
function FeedbackSection({ articleId }: { articleId: number }) {
  const { toast } = useToast()
  const queryClient = useQueryClient()
  const readOnly = useAuth().user?.role === 'demo'
  const [open, setOpen] = useState(false)
  if (readOnly) return null

  return (
    <Card>
      <CardContent className="py-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            这篇文章的相关性和质量如何？反馈直接用于信源治理与排序优化。
          </p>
          <Button variant="outline" size="sm" onClick={() => setOpen((v) => !v)}>
            {open ? '收起' : '写反馈'}
          </Button>
        </div>
        {open && (
          <div className="mt-2 border-t pt-2">
            <FeedbackForm
              onSubmit={async (feedback) => {
                try {
                  const res = await apiClient.feedback.submit({
                    article_id: articleId,
                    relevance_score: feedback.relevance_score,
                    quality_score: feedback.quality_score,
                    notes: feedback.notes,
                  })
                  toast({ title: '反馈已提交', description: '感谢您的评分！' })
                  if (res.hidden_from_top20) {
                    await invalidateReaderLists(queryClient)
                  }
                } catch (err: any) {
                  toast({
                    title: '提交失败',
                    description: apiErrorMessage(err),
                    variant: 'destructive',
                  })
                  throw err
                }
              }}
            />
          </div>
        )}
      </CardContent>
    </Card>
  )
}

export default function ArticleDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const articleId = Number(id)

  const validArticleId = Number.isInteger(articleId) && articleId > 0
  const [detail, setDetail] = useState<Detail | null>(null)
  const [loading, setLoading] = useState(validArticleId)
  const [error, setError] = useState<string | null>(validArticleId ? null : '文章 ID 不正确')
  const [contentZh, setContentZh] = useState<string | null>(null)
  const [translating, setTranslating] = useState(false)
  const [translateError, setTranslateError] = useState<string | null>(null)
  const [showZh, setShowZh] = useState(true)

  useEffect(() => {
    if (!validArticleId) return
    let cancelled = false
    apiClient.content
      .getDetail(articleId)
      .then((detail: Detail) => {
        if (cancelled) return
        setDetail(detail)
        setContentZh(detail.content_zh || null)
        // 自动翻译: 非中文正文打开即触发 (服务端缓存, 仅首次付费)。
        // 判断基于 language 字段/正文本身 —— 标题可能已是中文译题, 不能作为依据
        const contentIsChinese = articleBodyIsChinese(detail)
        if (!detail.content_zh && !contentIsChinese && detail.content) {
          setTranslating(true)
          apiClient.content
            .translateContent(articleId)
            .then((result: { content_zh: string | null; cached: boolean; skipped?: string }) => {
              // skipped=zh/moderated 时不覆盖: 前者按钮已隐藏, 后者由手动重试给出提示
              if (!cancelled && result.content_zh) setContentZh(result.content_zh)
            })
            .catch(() => {
              // 自动翻译失败静默: 原文仍可读
            })
            .finally(() => {
              if (!cancelled) setTranslating(false)
            })
        }
      })
      .catch(() => {
        if (!cancelled) setError('文章不存在或加载失败')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [articleId, validArticleId])

  const originalParagraphs = useMemo(() => htmlToParagraphs(detail?.content), [detail?.content])
  const zhParagraphs = useMemo(() => htmlToParagraphs(contentZh), [contentZh])
  // 译文回插原文图片 (翻译剥 HTML 丢图, 见 mergeImagesIntoZh 注释)
  const zhBlocks = useMemo(
    () => mergeImagesIntoZh(zhParagraphs, extractImageUrls(detail?.content)),
    [zhParagraphs, detail?.content]
  )
  const isChineseArticle = useMemo(
    () => !!detail && articleBodyIsChinese(detail),
    [detail]
  )
  const hasTranslation = !!contentZh

  async function retryTranslate() {
    if (translating) return
    setTranslating(true)
    setTranslateError(null)
    try {
      const result = await apiClient.content.translateContent(articleId)
      if (result.content_zh) {
        setContentZh(result.content_zh)
        setShowZh(true)
      } else if (result.skipped === 'moderated') {
        setTranslateError('该内容被翻译服务风控拦截，无法提供译文')
      } else {
        setTranslateError('翻译失败，请稍后重试')
      }
    } catch {
      setTranslateError('翻译失败，请稍后重试')
    } finally {
      setTranslating(false)
    }
  }

  const displayTitle = detail?.title
  const originalTitle =
    detail?.translated && detail.title_original && detail.title_original !== detail.title
      ? detail.title_original
      : null

  // 动态页标题: 文章标题
  useEffect(() => {
    document.title = displayTitle ? `${displayTitle} · IA秒知零一` : '文章 · IA秒知零一'
  }, [displayTitle])

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Button asChild variant="ghost" size="sm">
          <Link href="/">
            <ArrowLeft className="mr-1 h-4 w-4" />
            返回内容流
          </Link>
        </Button>
      </div>

      {loading ? (
        <div className="space-y-4 py-6">
          <div className="h-8 w-3/4 animate-pulse rounded-md bg-muted" />
          <div className="h-4 w-1/2 animate-pulse rounded-md bg-muted" />
          <div className="h-64 w-full animate-pulse rounded-md bg-muted" />
        </div>
      ) : error || !detail ? (
        <Card>
          <CardContent className="py-10 text-center text-muted-foreground">{error || '文章不存在'}</CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          <Card>
            <CardContent className="py-6">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                {(detail.domain?.name || detail.domain_name) && (
                  <Badge variant="secondary">{detail.domain?.name || detail.domain_name}</Badge>
                )}
                {detail.is_top20 && <Badge>Top20</Badge>}
                {typeof detail.final_rank_score === 'number' && !detail.is_top20 && (
                  <QualityBadge
                    score={detail.final_rank_score}
                    percentile={detail.final_rank_percentile}
                  />
                )}
                {detail.language && detail.language !== 'zh' && (
                  <Badge variant="outline" className="font-mono uppercase">
                    {detail.language}
                  </Badge>
                )}
              </div>

              <h1 className="text-2xl font-bold leading-snug">{displayTitle}</h1>
              {originalTitle && (
                <p className="mt-1 text-sm text-muted-foreground">原标题：{originalTitle}</p>
              )}

              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
                {(detail.source?.name || detail.source_name) && (
                  <span>来源：{detail.source?.name || detail.source_name}</span>
                )}
                {detail.author && <span>作者：{detail.author}</span>}
                <span>{formatDate(detail.published_at, detail.published_at_estimated)}</span>
                {!!detail.word_count && detail.word_count > 0 && (
                  <span>约 {Math.max(1, Math.round(detail.word_count / 400))} 分钟读完</span>
                )}
              </div>

              {detail.has_policy_fields && (
                <div className="mt-3 flex flex-wrap gap-2">
                  {detail.doc_type && <Badge>{detail.doc_type}</Badge>}
                  {detail.doc_region && <Badge variant="outline">{detail.doc_region}</Badge>}
                  {detail.doc_number && <Badge variant="outline" className="font-mono">{detail.doc_number}</Badge>}
                  {detail.doc_issuing_authority && <Badge variant="outline">{detail.doc_issuing_authority}</Badge>}
                  {detail.doc_effective_date && (
                    <Badge variant="outline">{detail.doc_effective_date} 起施行</Badge>
                  )}
                </div>
              )}

              {detail.p2_reasoning && (
                <div
                  className="mt-3 rounded-md bg-muted/60 px-3 py-2 text-xs text-muted-foreground"
                  title="LLM 精排推荐理由"
                >
                  💡 {detail.p2_reasoning}
                </div>
              )}

              <div className="mt-4 flex flex-wrap gap-2">
                {/* 中文正文没有翻译可切换, 不渲染按钮 (此前渲染成点了没反应的"中文原文")。
                    译文与外链的叫法区分开: 此前切换按钮也叫"阅读原文", 与右侧外链按钮同名 */}
                {!isChineseArticle && (
                  <Button
                    variant="secondary"
                    size="sm"
                    disabled={translating}
                    onClick={() => (hasTranslation ? setShowZh(!showZh) : void retryTranslate())}
                  >
                    <Languages className="mr-1 h-4 w-4" />
                    {translating
                      ? '正在翻译…'
                      : hasTranslation
                        ? showZh
                          ? '查看原文'
                          : '查看译文'
                        : '翻译成中文'}
                  </Button>
                )}
                <Button asChild variant="outline" size="sm">
                  <a href={detail.url} target="_blank" rel="noopener noreferrer">
                    阅读原文
                    <ExternalLink className="ml-1 h-3.5 w-3.5" />
                  </a>
                </Button>
              </div>
            </CardContent>
          </Card>

          {translateError && (
            <div className="rounded-md border border-destructive/50 bg-destructive/10 px-4 py-2 text-sm text-destructive">
              {translateError}
              <button className="ml-2 underline" onClick={() => void retryTranslate()}>
                重试
              </button>
            </div>
          )}

          <Card>
            <CardContent className="py-6">
              {translating && !contentZh && (
                <div className="mb-4 flex items-center gap-2 text-sm text-muted-foreground">
                  <Languages className="h-4 w-4 animate-pulse" />
                  正在把全文翻译成中文，长文约需 10~30 秒…
                </div>
              )}

              {contentZh && showZh && zhParagraphs.length > 0 ? (
                <div className="space-y-4">
                  {zhBlocks.map((block, i) =>
                    block.kind === 'img' ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        key={`zh-img-${i}`}
                        src={block.value}
                        loading="lazy"
                        alt=""
                        className="max-w-full rounded-lg"
                        style={{ height: 'auto', margin: '8px 0' }}
                      />
                    ) : (
                      <p key={`zh-${i}`} className="leading-7">
                        {block.value}
                      </p>
                    )
                  )}
                  <p className="pt-2 text-xs text-muted-foreground">
                    以上为 AI 中文翻译，语义以原文为准。
                  </p>
                </div>
              ) : isHtmlContent(detail.content) ? (
                // 原文快照为带格式 HTML (含图片/链接/表格): 直接渲染
                <div
                  className="article-rich-content leading-7"
                  dangerouslySetInnerHTML={{ __html: sanitizeRichHtml(detail.content || '') }}
                />
              ) : originalParagraphs.length > 0 ? (
                <div className="space-y-4">
                  {originalParagraphs.map((p, i) => (
                    <p key={`orig-${i}`} className="leading-7">
                      {p}
                    </p>
                  ))}
                </div>
              ) : detail.excerpt ? (
                <p className="leading-7">{detail.excerpt}</p>
              ) : (
                <div className="py-8 text-center text-muted-foreground">
                  暂未采集到正文，可阅读原网站完整内容。
                  <div className="mt-3">
                    <Button asChild variant="outline" size="sm">
                      <a href={detail.url} target="_blank" rel="noopener noreferrer">
                        打开原文
                      </a>
                    </Button>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          <FeedbackSection articleId={articleId} />

          <p className="text-center text-xs text-muted-foreground">
            正文为本站抓取的本地快照；内容来自原始信源，版权归原作者所有。
          </p>
        </div>
      )}
    </div>
  )
}
