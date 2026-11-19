import { useRef, useState } from 'react'
import { ScrollView, Text, View } from '@tarojs/components'
import Taro, { useDidShow, usePullDownRefresh, useReachBottom } from '@tarojs/taro'
import ArticleCard from '../../components/ArticleCard'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import { readCache, writeCache } from '../../services/storage'
import type { Article, PolicyFacets } from '../../types/api'
import { getArticleId } from '../../utils/article'
import { mergeUniqueById } from '../../utils/merge'
import './index.css'

const PAGE_SIZE = 20
type PolicyCache = { facets: PolicyFacets; items: Article[]; total: number }

function cacheKey(owner: string, region: string | null, docType: string | null): string {
  return `${owner}.policy.${region ?? 'all'}.${docType ?? 'all'}`
}

export default function PolicyPage() {
  const [ready, setReady] = useState(false)
  const [userId, setUserId] = useState('')
  const [facets, setFacets] = useState<PolicyFacets | null>(null)
  const [region, setRegion] = useState<string | null>(null)
  const [docType, setDocType] = useState<string | null>(null)
  const [items, setItems] = useState<Article[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const requestId = useRef(0)
  const initialized = useRef(false)

  function applyCache(owner: string, nextRegion: string | null, nextType: string | null) {
    const cache = readCache<PolicyCache>(cacheKey(owner, nextRegion, nextType))
    setFacets(cache?.data.facets || null)
    setItems(cache?.data.items || [])
    setTotal(cache?.data.total || 0)
  }

  async function load(
    reset: boolean,
    owner = userId,
    nextRegion = region,
    nextType = docType,
    current = items
  ) {
    const sequence = ++requestId.current
    if (reset) setLoading(true)
    else setLoadingMore(true)
    setError(null)
    try {
      const [facetsResponse, page] = await Promise.all([
        facets ? Promise.resolve(facets) : api.policy.facets(),
        api.policy.list({
          region: nextRegion ?? undefined,
          docType: nextType ?? undefined,
          skip: reset ? 0 : current.length
        })
      ])
      if (sequence !== requestId.current) return
      const nextItems = reset ? page.items : mergeUniqueById(current, page.items, getArticleId)
      const facetsData = facetsResponse || { regions: [], doc_types: [], authorities: [], domains: [] }
      setFacets(facetsData)
      setItems(nextItems)
      setTotal(page.total ?? 0)
      writeCache<PolicyCache>(cacheKey(owner, nextRegion, nextType), {
        facets: facetsData,
        items: nextItems,
        total: page.total ?? 0
      })
    } catch (cause) {
      if (sequence === requestId.current) setError(errorMessage(cause))
    } finally {
      if (sequence === requestId.current) {
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }

  usePullDownRefresh(async () => {
    try {
      await load(true)
    } finally {
      Taro.stopPullDownRefresh()
    }
  })

  useReachBottom(() => {
    if (!loading && !loadingMore && items.length < total) void load(false)
  })

  useDidShow(async () => {
    if (initialized.current) return
    initialized.current = true
    try {
      const user = await ensureSession()
      setUserId(user.id)
      applyCache(user.id, region, docType)
      setReady(true)
      await load(true, user.id, region, docType)
    } catch {
      setLoading(false)
      redirectToLogin()
    }
  })

  function changeFilter(nextRegion: string | null, nextType: string | null) {
    if (nextRegion === region && nextType === docType) return
    setRegion(nextRegion)
    setDocType(nextType)
    applyCache(userId, nextRegion, nextType)
    void load(true, userId, nextRegion, nextType, [])
  }

  const hasFilters = region !== null || docType !== null

  return (
    <View className='page'>
      <View className='container'>
        <View className='policy-hero'>
          <Text className='policy-eyebrow'>POLICY RADAR</Text>
          <Text className='policy-hero-title'>政策速览</Text>
          <Text className='policy-hero-sub'>集中跟踪地区、文种与最新发布动态</Text>
          <View className='policy-stats'>
            <View className='policy-stat'><Text className='policy-stat-value'>{total}</Text><Text className='policy-stat-label'>当前结果</Text></View>
            <View className='policy-stat'><Text className='policy-stat-value'>{facets?.regions.length ?? 0}</Text><Text className='policy-stat-label'>覆盖地区</Text></View>
            <View className='policy-stat'><Text className='policy-stat-value'>{facets?.doc_types.length ?? 0}</Text><Text className='policy-stat-label'>政策文种</Text></View>
          </View>
        </View>

        <View className='policy-filter' aria-label='政策筛选'>
          <View className='policy-filter-heading'>
            <Text>地区</Text>
            {hasFilters && <Text className='policy-filter-reset' onClick={() => changeFilter(null, null)}>重置筛选</Text>}
          </View>
          <ScrollView scrollX enhanced showScrollbar={false} className='policy-filter-scroll'>
            <View className='policy-filter-track'>
              <View className={`policy-chip ${region === null ? 'policy-chip-active' : ''}`} hoverClass='pressable-hover' onClick={() => changeFilter(null, docType)}>全国</View>
              {(facets?.regions || []).map((item) => (
                <View key={item} className={`policy-chip ${region === item ? 'policy-chip-active' : ''}`} hoverClass='pressable-hover' onClick={() => changeFilter(item, docType)}>{item}</View>
              ))}
            </View>
          </ScrollView>
          <View className='policy-filter-heading policy-filter-type'>文种</View>
          <ScrollView scrollX enhanced showScrollbar={false} className='policy-filter-scroll'>
            <View className='policy-filter-track'>
              <View className={`policy-chip ${docType === null ? 'policy-chip-active' : ''}`} hoverClass='pressable-hover' onClick={() => changeFilter(region, null)}>全部文种</View>
              {(facets?.doc_types || []).map((item) => (
                <View key={item} className={`policy-chip ${docType === item ? 'policy-chip-active' : ''}`} hoverClass='pressable-hover' onClick={() => changeFilter(region, item)}>{item}</View>
              ))}
            </View>
          </ScrollView>
        </View>

        <View className='section-heading'>
          <Text className='section-title'>政策文件</Text>
          <Text className='section-note'>最新发布 · {total} 份</Text>
        </View>

        {!ready || (loading && items.length === 0) ? (
          <StateView loading />
        ) : error && items.length === 0 ? (
          <StateView error={error} onRetry={() => load(true)} />
        ) : items.length === 0 ? (
          <StateView
            empty
            emptyTitle='没有符合条件的政策'
            emptyDescription={hasFilters ? '当前组合较精确，可重置筛选查看全部政策。' : '政策采集与整理完成后会展示在这里。'}
            actionText={hasFilters ? '重置筛选' : undefined}
            onAction={hasFilters ? () => changeFilter(null, null) : undefined}
          />
        ) : (
          <>
            {error && (
              <View className='notice notice-error'>
                <Text>{error}</Text>
                <Text className='notice-retry' onClick={() => load(items.length < total && !loading ? false : true)}>重试</Text>
              </View>
            )}
            <View className='list-gap'>
              {items.map((article) => <ArticleCard key={getArticleId(article)} article={article} />)}
            </View>
            <View className='list-footer'>
              {loadingMore ? '正在加载更多…' : items.length < total ? '继续上拉加载更多' : `已显示全部 ${total} 份政策`}
            </View>
          </>
        )}
      </View>
    </View>
  )
}
