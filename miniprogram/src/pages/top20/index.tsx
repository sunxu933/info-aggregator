import { useRef, useState } from 'react'
import { Picker, Text, View } from '@tarojs/components'
import Taro, { useDidShow, usePullDownRefresh } from '@tarojs/taro'
import ArticleCard from '../../components/ArticleCard'
import DomainScroller from '../../components/DomainScroller'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import type { Domain, Top20Response } from '../../types/api'
import { getArticleId } from '../../utils/article'
import { formatAbsolute, toLocalDate } from '../../utils/date'
import './index.css'

export default function Top20Page() {
  const [domains, setDomains] = useState<Domain[]>([])
  const [domainId, setDomainId] = useState<number | null>(null)
  const [date, setDate] = useState(toLocalDate())
  const [data, setData] = useState<Top20Response | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const initialized = useRef(false)
  const requestId = useRef(0)

  async function load(domain = domainId, scoreDate = date) {
    const sequence = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const response = await api.articles.top20(domain, scoreDate)
      if (sequence === requestId.current) setData(response)
    } catch (cause) {
      if (sequence === requestId.current) {
        setData(null)
        setError(errorMessage(cause))
      }
    } finally {
      if (sequence === requestId.current) setLoading(false)
    }
  }

  async function bootstrap() {
    try {
      await ensureSession()
      const response = await api.domains.list()
      setDomains(response.items)
      await load()
    } catch (cause) {
      setLoading(false)
      if (!Taro.getStorageSync('info-aggregator.access-token')) redirectToLogin()
      else setError(errorMessage(cause))
    }
  }

  useDidShow(() => {
    if (!initialized.current) {
      initialized.current = true
      void bootstrap()
    }
  })

  usePullDownRefresh(async () => {
    try {
      await load()
    } finally {
      Taro.stopPullDownRefresh()
    }
  })

  function changeDomain(next: number | null) {
    setDomainId(next)
    void load(next, date)
  }

  function changeDate(value: string) {
    if (!value) return
    setDate(value)
    void load(domainId, value)
  }

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero'>
          <Text className='eyebrow'>每日信号</Text>
          <Text className='hero-title'>每日 Top20</Text>
          <Text className='hero-subtitle'>从当日评分中选出优先阅读的 20 篇内容</Text>
        </View>

        <DomainScroller domains={domains} value={domainId} onChange={changeDomain} />

        <View className='top20-toolbar card'>
          <View className='top20-toolbar-copy'>
            <Text className='top20-toolbar-label'>榜单日期</Text>
            <Text className='top20-toolbar-note'>按内容评分日查询</Text>
          </View>
          <Picker mode='date' value={date} end={toLocalDate()} onChange={(event) => changeDate(event.detail.value)}>
            <View className='top20-date' hoverClass='pressable-hover' aria-label={`选择榜单日期，当前 ${date}`}>
              <Text>{date}</Text><Text className='top20-date-arrow'>⌄</Text>
            </View>
          </Picker>
        </View>

        {loading ? (
          <StateView loading />
        ) : error ? (
          <StateView error={error} onRetry={() => load()} />
        ) : !data || data.items.length === 0 ? (
          <StateView
            empty
            emptyTitle='这一天还没有榜单'
            emptyDescription='榜单需要完成评分与 Top20 生成后才会出现，可切换其他日期或领域。'
            actionText={date !== toLocalDate() ? '回到今天' : undefined}
            onAction={date !== toLocalDate() ? () => changeDate(toLocalDate()) : undefined}
          />
        ) : (
          <>
            <View className='top20-summary'>
              <Text>{data.domain_name} · 共评价 {data.total_articles} 篇</Text>
              <Text>生成于 {formatAbsolute(data.generated_at) || data.generated_at}</Text>
            </View>
            <View className='list-gap'>
              {data.items.map((article) => (
                <ArticleCard key={getArticleId(article)} article={article} showRank />
              ))}
            </View>
          </>
        )}
      </View>
    </View>
  )
}
