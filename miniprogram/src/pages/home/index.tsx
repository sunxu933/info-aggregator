import { useRef, useState } from 'react'
import { Button, Text, View } from '@tarojs/components'
import Taro, { useDidShow, usePullDownRefresh, useReachBottom } from '@tarojs/taro'
import ArticleCard from '../../components/ArticleCard'
import DomainScroller from '../../components/DomainScroller'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import { readCache, writeCache } from '../../services/storage'
import type { Article, Domain, PageResult } from '../../types/api'
import { getArticleId } from '../../utils/article'
import { formatAbsolute } from '../../utils/date'
import { mergeUniqueById } from '../../utils/merge'
import './index.css'

const PAGE_SIZE = 20

type FeedCache = Pick<PageResult<Article>, 'items' | 'total'>

export default function HomePage() {
  const [ready, setReady] = useState(false)
  const [userId, setUserId] = useState('')
  const [domains, setDomains] = useState<Domain[]>([])
  const [domainId, setDomainId] = useState<number | null>(null)
  const [top20Only, setTop20Only] = useState(false)
  const [items, setItems] = useState<Article[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [cachedAt, setCachedAt] = useState<string | null>(null)
  const initialized = useRef(false)
  const requestId = useRef(0)

  function cacheKey(owner: string, domain: number | null, onlyTop20: boolean) {
    return `${owner}.feed.${domain ?? 'all'}.${onlyTop20 ? 'top20' : 'all'}`
  }

  function applyCache(owner: string, domain: number | null, onlyTop20: boolean) {
    const cache = readCache<FeedCache>(cacheKey(owner, domain, onlyTop20))
    setItems(cache?.data.items || [])
    setTotal(cache?.data.total || 0)
    setCachedAt(cache?.savedAt || null)
  }

  async function loadFeed(reset: boolean, owner = userId, domain = domainId, onlyTop20 = top20Only) {
    const sequence = ++requestId.current
    if (reset) setLoading(true)
    else setLoadingMore(true)
    setError(null)
    try {
      const response = await api.content.list({
        domainId: domain,
        top20Only: onlyTop20,
        skip: reset ? 0 : items.length,
        limit: PAGE_SIZE
      })
      if (sequence !== requestId.current) return
      const nextItems = reset
        ? response.items
        : mergeUniqueById(items, response.items, getArticleId)
      setItems(nextItems)
      setTotal(response.total)
      if (reset) {
        writeCache<FeedCache>(cacheKey(owner, domain, onlyTop20), {
          items: response.items,
          total: response.total
        })
        setCachedAt(null)
      }
    } catch (cause) {
      if (sequence === requestId.current) setError(errorMessage(cause))
    } finally {
      if (sequence === requestId.current) {
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }

  async function bootstrap() {
    try {
      const user = await ensureSession()
      setUserId(user.id)
      applyCache(user.id, domainId, top20Only)
      setReady(true)
      const [domainResponse] = await Promise.all([
        api.domains.list(),
        loadFeed(true, user.id)
      ])
      setDomains(domainResponse.items)
    } catch (cause) {
      setLoading(false)
      if (!Taro.getStorageSync('info-aggregator.access-token')) {
        redirectToLogin()
      } else {
        setReady(true)
        setError(errorMessage(cause))
      }
    }
  }

  useDidShow(() => {
    const pending = Taro.getStorageSync('info-aggregator.pending-domain')
    Taro.removeStorageSync('info-aggregator.pending-domain')
    if (initialized.current && pending) {
      const nextDomain = Number(pending)
      setDomainId(nextDomain)
      setTop20Only(false)
      applyCache(userId, nextDomain, false)
      void loadFeed(true, userId, nextDomain, false)
      return
    }
    if (!initialized.current) {
      initialized.current = true
      void bootstrap()
    }
  })

  usePullDownRefresh(async () => {
    try {
      await Promise.all([
        loadFeed(true),
        api.domains.list().then((response) => setDomains(response.items))
      ])
    } finally {
      Taro.stopPullDownRefresh()
    }
  })

  useReachBottom(() => {
    if (!loading && !loadingMore && items.length < total) {
      void loadFeed(false)
    }
  })

  function changeDomain(nextDomain: number | null) {
    if (nextDomain === domainId) return
    setDomainId(nextDomain)
    applyCache(userId, nextDomain, top20Only)
    void loadFeed(true, userId, nextDomain, top20Only)
  }

  function toggleTop20() {
    const next = !top20Only
    setTop20Only(next)
    applyCache(userId, domainId, next)
    void loadFeed(true, userId, domainId, next)
  }

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero'>
          <Text className='eyebrow'>为你精选</Text>
          <View className='hero-row'>
            <View>
              <Text className='hero-title'>关注领域，一键检索</Text>
              <Text className='hero-subtitle'>自定义信源，按相关度与时效排序汇总</Text>
            </View>
            <Button
              className={`button button-ghost home-top20-toggle ${top20Only ? 'home-top20-active' : ''}`}
              hoverClass='button-hover'
              aria-pressed={top20Only}
              onClick={toggleTop20}
            >
              {top20Only ? '查看全部' : '只看 Top20'}
            </Button>
          </View>
        </View>

        <DomainScroller domains={domains} value={domainId} onChange={changeDomain} />

        <View className='home-list-heading'>
          <Text className='section-note'>{top20Only ? '每日高分内容' : '共'} {total} 篇 · 最新优先</Text>
          {cachedAt && items.length > 0 && <Text className='home-cache'>更新于 {formatAbsolute(cachedAt)}</Text>}
        </View>

        {!ready || (loading && items.length === 0) ? (
          <StateView loading />
        ) : error && items.length === 0 ? (
          <StateView error={error} onRetry={() => loadFeed(true)} />
        ) : items.length === 0 ? (
          <StateView
            empty
            emptyTitle={top20Only ? '当前筛选下暂无 Top20 内容' : '当前账号还没有精选内容'}
            emptyDescription={top20Only ? '可切换查看全部内容，或前往每日榜单选择其他日期。' : '文章完成信源采集与质量评分后会展示在这里。新账号可先在 Web 端配置领域和信源。'}
            actionText={top20Only ? '查看全部内容' : '查看每日榜单'}
            onAction={top20Only ? toggleTop20 : () => Taro.switchTab({ url: '/pages/top20/index' })}
          />
        ) : (
          <>
            {error && (
              <View className='notice notice-error'>
                <Text>{error}</Text>
                <Text className='notice-retry' onClick={() => loadFeed(items.length < total && !loading ? false : true)}>重试</Text>
              </View>
            )}
            <View className='list-gap'>
              {items.map((article) => <ArticleCard key={getArticleId(article)} article={article} />)}
            </View>
            <View className='list-footer'>
              {loadingMore ? '正在加载更多…' : items.length < total ? '继续上拉加载更多' : `已读完本组 ${total} 篇精选`}
            </View>
          </>
        )}
      </View>
    </View>
  )
}
