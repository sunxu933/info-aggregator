import { useRef, useState } from 'react'
import { Text, View } from '@tarojs/components'
import Taro, { useDidShow, usePullDownRefresh, useReachBottom } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import { readCache, writeCache } from '../../services/storage'
import type { Article, PolicyFacets } from '../../types/api'
import { openArticle } from '../../utils/navigation'
import { formatRelative } from '../../utils/date'
import './index.css'

const PAGE_SIZE = 20
type PolicyCache = { facets: PolicyFacets; items: Article[]; total: number }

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

  const cacheId = `policy.${region ?? 'all'}.${docType ?? 'all'}`

  function applyCache(owner: string, r: string | null, d: string | null) {
    const cache = readCache<PolicyCache>(`${owner}.${cacheId}`)
    if (cache?.data) {
      setFacets(cache.data.facets)
      setItems(cache.data.items)
      setTotal(cache.data.total)
    }
  }

  async function load(reset: boolean, owner = userId, r = region, d = docType) {
    const sequence = ++requestId.current
    if (reset) setLoading(true)
    else setLoadingMore(true)
    setError(null)
    try {
      const facetsResponse = await api.policy.facets()
      const page = await api.policy.list({
        region: r ?? undefined,
        docType: d ?? undefined,
        skip: reset ? 0 : items.length,
      })
      if (sequence !== requestId.current) return
      const nextItems = reset ? page.items : [...items, ...page.items]
      const facetsData: PolicyFacets = facetsResponse || { regions: [], doc_types: [], authorities: [], domains: [] }
      setFacets(facetsData)
      setItems(nextItems)
      setTotal(page.total ?? 0)
      writeCache(`${owner}.${cacheId}`, {
        data: { facets: facetsData, items: nextItems, total: page.total ?? 0 },
        savedAt: new Date().toISOString()
      })
    } catch (err) {
      if (sequence !== requestId.current) return
      setError(errorMessage(err))
    } finally {
      if (sequence === requestId.current) {
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }

  usePullDownRefresh(async () => {
    await load(true)
    Taro.stopPullDownRefresh()
  })

  useReachBottom(() => {
    if (!loading && !loadingMore && items.length < total) load(false)
  })

  useDidShow(async () => {
    if (initialized.current) return
    initialized.current = true
    try {
      const user = await ensureSession()
      setUserId(user.id)
      setReady(true)
      applyCache(user.id, region, docType)
      await load(true, user.id, region, docType)
    } catch {
      redirectToLogin()
    }
  })

  function pickRegion(value: string | null) {
    setRegion(value)
    load(true, userId, value, docType)
  }

  function pickDocType(value: string | null) {
    setDocType(value)
    load(true, userId, region, value)
  }

  return (
    <View className='policy-page'>
      <View className='pol-hero'>
        <View className='pol-hero-title'>房地产政策 · 新政速览</View>
        <View className='pol-hero-sub'>供给侧 / 改造更新 / 行业治理 / 调控工具 / 交易信贷</View>
        <View className='pol-stats'>
          <View className='pol-stat'><Text className='num'>{total}</Text><Text className='lbl'>在库政策</Text></View>
          <View className='pol-stat'><Text className='num'>{facets?.regions?.length ?? 0}</Text><Text className='lbl'>覆盖地区</Text></View>
          <View className='pol-stat'><Text className='num'>{facets?.doc_types?.length ?? 0}</Text><Text className='lbl'>文种</Text></View>
        </View>
      </View>

      <View className='chip-row'>
        <View className={`chip ${region === null ? 'on' : ''}`} onClick={() => { setRegion(null); load(true, userId, null, docType) }}>全国</View>
        {(facets?.regions ?? []).slice(0, 8).map((r) => (
          <View key={r} className={`chip ${region === r ? 'on' : ''}`} onClick={() => { setRegion(r); load(true, userId, r, docType) }}>{r}</View>
        ))}
      </View>
      <View className='chip-row chip-row-2nd'>
        <View className={`chip small ${docType === null ? 'on' : ''}`} onClick={() => { setDocType(null); load(true, userId, region, null) }}>全部文种</View>
        {(facets?.doc_types ?? []).slice(0, 6).map((d) => (
          <View key={d} className={`chip small ${docType === d ? 'on' : ''}`} onClick={() => { setDocType(d); load(true, userId, region, d) }}>{d}</View>
        ))}
      </View>

      <StateView loading={loading} error={error} empty={items.length === 0} emptyTitle='该筛选下暂无政策' onRetry={() => load(true)} />
      {items.length > 0 && (
        <View className='pol-list'>
          {items.map((article) => (
            <View key={article.id} className='pol-item' onClick={() => openArticle(article.id)}>
              <View className='pol-tag-row'>
                {(article.title.match(/(意见|通知|办法|条例|细则|方案|措施)/g) ?? []).slice(0, 1).map((tag) => (
                  <Text key={tag} className='pol-tag red'>{tag}</Text>
                ))}
                {article.domain_name ? <Text className='pol-tag'>{article.domain_name}</Text> : null}
              </View>
              <View className='pol-title'>{article.title}</View>
              <View className='pol-meta'>{formatRelative(article.published_at ?? article.fetched_at)}</View>
            </View>
          ))}
          {loadingMore && <View className='loading-more'>加载中…</View>}
          {items.length >= total && items.length > 0 && <View className='end-line'>已加载全部政策</View>}
        </View>
      )}
    </View>
  )
}
