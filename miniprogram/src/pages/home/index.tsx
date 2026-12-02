import { useRef, useState } from 'react'
import { Button, Text, View } from '@tarojs/components'
import Taro, { useDidShow, usePullDownRefresh } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import { isSourceFailed, latestSourceFetch, loadWorkspace, type WorkspaceSnapshot } from '../../services/workspace'
import { formatAbsolute, formatRelative } from '../../utils/date'
import './index.css'

const EMPTY_WORKSPACE: WorkspaceSnapshot = { domains: [], sources: [], taskStats: null }

export default function HomePage() {
  const [workspace, setWorkspace] = useState<WorkspaceSnapshot>(EMPTY_WORKSPACE)
  const [readOnly, setReadOnly] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [busyDomain, setBusyDomain] = useState<number | null>(null)
  const initialized = useRef(false)
  const requestId = useRef(0)

  async function load() {
    const sequence = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const snapshot = await loadWorkspace(true)
      if (sequence === requestId.current) setWorkspace(snapshot)
    } catch (cause) {
      if (sequence === requestId.current) setError(errorMessage(cause))
    } finally {
      if (sequence === requestId.current) setLoading(false)
    }
  }

  async function bootstrap() {
    try {
      const user = await ensureSession()
      setReadOnly(user.role === 'demo')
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
    } else {
      void load()
    }
  })

  usePullDownRefresh(async () => {
    try {
      await load()
    } finally {
      Taro.stopPullDownRefresh()
    }
  })

  async function triggerFetch(domainId: number) {
    if (busyDomain !== null) return
    setBusyDomain(domainId)
    try {
      await api.tasks.triggerFetch(domainId)
      Taro.showToast({ title: '采集任务已提交', icon: 'success' })
      await load()
    } catch (cause) {
      Taro.showToast({ title: errorMessage(cause), icon: 'none', duration: 3000 })
    } finally {
      setBusyDomain(null)
    }
  }

  const { domains, sources, taskStats } = workspace
  const activeDomains = domains.filter((domain) => domain.status === 'active')
  const activeSources = sources.filter((source) => source.is_active)
  const failedSources = sources.filter(isSourceFailed)
  const latestFetch = latestSourceFetch(sources)
  const runningTasks = (taskStats?.pending_tasks ?? 0) + (taskStats?.running_tasks ?? 0)

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero home-hero'>
          <View>
            <Text className='eyebrow'>PERSONAL WORKSPACE</Text>
            <Text className='hero-title'>我的订阅</Text>
            <Text className='hero-subtitle'>管理自己的信息来源，随时掌握采集进度。</Text>
          </View>
          <Button className='button button-primary home-manage' onClick={() => Taro.switchTab({ url: '/pages/policy/index' })}>管理订阅</Button>
        </View>

        {readOnly && <View className='notice'>当前为只读演示账号，可查看配置，但不能修改订阅或启动任务。</View>}

        <View className='metric-grid'>
          <View className='metric-card card'><Text className='metric-value'>{activeDomains.length}</Text><Text className='metric-label'>活跃领域</Text></View>
          <View className='metric-card card'><Text className='metric-value'>{activeSources.length}</Text><Text className='metric-label'>启用信源</Text></View>
          <View className='metric-card card'><Text className={`metric-value ${failedSources.length ? 'metric-danger' : ''}`}>{failedSources.length}</Text><Text className='metric-label'>异常信源</Text></View>
          <View className='metric-card card'><Text className='metric-value'>{runningTasks}</Text><Text className='metric-label'>待执行 / 进行中</Text></View>
        </View>

        <View className='home-sync card'>
          <View className={`home-sync-dot ${failedSources.length ? 'home-sync-dot-warning' : ''}`} />
          <View className='home-sync-copy'>
            <Text className='home-sync-title'>{latestFetch ? '最近一次采集' : '尚未记录采集时间'}</Text>
            <Text className='home-sync-time'>{latestFetch ? `${formatRelative(latestFetch)} · ${formatAbsolute(latestFetch)}` : '添加信源后可手动启动首次采集'}</Text>
          </View>
          <Text className='link' onClick={() => Taro.switchTab({ url: '/pages/top20/index' })}>任务详情 ›</Text>
        </View>

        <View className='section-heading'>
          <Text className='section-title'>订阅领域</Text>
          <Text className='section-note'>{domains.length} 个领域 · {sources.length} 个信源</Text>
        </View>

        {loading && domains.length === 0 ? (
          <StateView loading />
        ) : error && domains.length === 0 ? (
          <StateView error={error} onRetry={() => void load()} />
        ) : domains.length === 0 ? (
          <StateView
            empty
            emptyTitle='从第一个订阅领域开始'
            emptyDescription='创建你关心的主题，再添加自己的网站或 RSS 信源。'
            actionText='创建订阅领域'
            onAction={() => Taro.switchTab({ url: '/pages/policy/index' })}
          />
        ) : (
          <View className='list-gap'>
            {domains.map((domain) => {
              const domainSources = sources.filter((source) => source.domain_id === domain.id)
              const enabled = domainSources.filter((source) => source.is_active).length
              const failures = domainSources.filter(isSourceFailed).length
              return (
                <View className='tool-domain-card card' key={domain.id}>
                  <View className='tool-card-head'>
                    <View className='tool-card-copy'>
                      <Text className='tool-card-title'>{domain.name}</Text>
                      <Text className='tool-card-description'>{domain.description || '未填写领域描述'}</Text>
                    </View>
                    <Text className={`status-pill ${domain.status === 'active' ? 'status-success' : 'status-neutral'}`}>{domain.status === 'active' ? '已启用' : '已暂停'}</Text>
                  </View>
                  <View className='home-domain-meta'>
                    <Text>{enabled}/{domainSources.length} 个信源启用</Text>
                    <Text className={failures ? 'home-domain-warning' : ''}>{failures ? `${failures} 个异常` : '运行正常'}</Text>
                  </View>
                  <View className='home-domain-actions'>
                    <Button className='button button-secondary' onClick={() => Taro.navigateTo({ url: `/pages/domain-manage/index?id=${domain.id}` })}>配置信源</Button>
                    {!readOnly && <Button className='button button-primary' loading={busyDomain === domain.id} disabled={busyDomain !== null || domain.status !== 'active' || enabled === 0} onClick={() => void triggerFetch(domain.id)}>立即采集</Button>}
                  </View>
                </View>
              )
            })}
          </View>
        )}
        {error && domains.length > 0 && <View className='notice notice-error'><Text>{error}</Text><Text className='notice-retry' onClick={() => void load()}>重试</Text></View>}
        <View className='list-footer'>收藏与原文链接请在「收藏」中管理</View>
      </View>
    </View>
  )
}
