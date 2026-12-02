import { useRef, useState } from 'react'
import { Button, Input, Text, View } from '@tarojs/components'
import Taro, { useDidShow, usePullDownRefresh } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import { isSourceFailed, loadWorkspace, type WorkspaceSnapshot } from '../../services/workspace'
import './index.css'

export default function ManagePage() {
  const [workspace, setWorkspace] = useState<WorkspaceSnapshot>({ domains: [], sources: [], taskStats: null })
  const [customName, setCustomName] = useState('')
  const [customDesc, setCustomDesc] = useState('')
  const [creating, setCreating] = useState(false)
  const [readOnly, setReadOnly] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const initialized = useRef(false)
  const requestId = useRef(0)

  async function load() {
    const sequence = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const snapshot = await loadWorkspace()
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

  async function createDomain() {
    const name = customName.trim()
    if (creating || readOnly) return
    if (name.length < 2) {
      setMessage('领域名称至少需要 2 个字符')
      return
    }
    setCreating(true)
    setMessage(null)
    try {
      const response = await api.interests.accept({
        name,
        description: customDesc.trim(),
        keywords: {},
        auto_discover: true
      })
      setCustomName('')
      setCustomDesc('')
      setMessage(`「${response.domain_name}」已创建，信源发现任务已提交。也可以进入领域手动添加网站或 RSS。`)
      await load()
    } catch (cause) {
      setMessage(errorMessage(cause))
    } finally {
      setCreating(false)
    }
  }

  const { domains, sources } = workspace
  const activeSources = sources.filter((source) => source.is_active).length
  const failures = sources.filter(isSourceFailed).length

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero'>
          <Text className='eyebrow'>SUBSCRIPTION SETTINGS</Text>
          <Text className='hero-title'>订阅管理</Text>
          <Text className='hero-subtitle'>按领域整理你的信源，自定义关键词与采集状态。</Text>
        </View>

        {readOnly && <View className='notice'>只读演示账号暂不能新建或修改订阅，请使用自己的平台账号。</View>}

        <View className='manage-overview card'>
          <View><Text className='manage-overview-value'>{domains.length}</Text><Text className='manage-overview-label'>全部领域</Text></View>
          <View><Text className='manage-overview-value'>{activeSources}</Text><Text className='manage-overview-label'>启用信源</Text></View>
          <View><Text className={`manage-overview-value ${failures ? 'metric-danger' : ''}`}>{failures}</Text><Text className='manage-overview-label'>异常信源</Text></View>
        </View>

        <View className='manage-create card'>
          <Text className='section-title'>新建订阅领域</Text>
          <Text className='manage-create-tip'>先创建主题并发现信源，之后可逐个调整网站与 RSS。</Text>
          <View className='field'>
            <Text className='field-label'>领域名称</Text>
            <Input className='input' value={customName} placeholder='例如：机器人、独立开发' placeholderClass='input-placeholder' maxlength={40} onInput={(event) => { setCustomName(event.detail.value); setMessage(null) }} />
          </View>
          <View className='field'>
            <Text className='field-label'>关注范围（可选）</Text>
            <Input className='input' value={customDesc} placeholder='说明你希望跟踪的具体方向' placeholderClass='input-placeholder' maxlength={200} onInput={(event) => setCustomDesc(event.detail.value)} />
          </View>
          <Button className='button button-primary button-block' loading={creating} disabled={readOnly || creating || customName.trim().length < 2} onClick={() => void createDomain()}>创建并发现信源</Button>
          {message && <View className='notice manage-message'><Text>{message}</Text></View>}
        </View>

        <View className='section-heading'>
          <Text className='section-title'>我的领域</Text>
          <Text className='section-note'>点击卡片管理关键词与信源</Text>
        </View>

        {loading && domains.length === 0 ? (
          <StateView loading />
        ) : error && domains.length === 0 ? (
          <StateView error={error} onRetry={() => void load()} />
        ) : domains.length === 0 ? (
          <StateView empty emptyTitle='还没有订阅领域' emptyDescription='使用上方表单创建第一个领域，或登录已有配置的 Web 平台账号。' />
        ) : (
          <View className='list-gap'>
            {domains.map((domain) => {
              const domainSources = sources.filter((source) => source.domain_id === domain.id)
              const enabled = domainSources.filter((source) => source.is_active).length
              const domainFailures = domainSources.filter(isSourceFailed).length
              return (
                <View className='tool-domain-card card' key={domain.id} hoverClass='pressable-hover' onClick={() => Taro.navigateTo({ url: `/pages/domain-manage/index?id=${domain.id}` })}>
                  <View className='tool-card-head'>
                    <View className='tool-card-copy'>
                      <Text className='tool-card-title'>{domain.name}</Text>
                      <Text className='tool-card-description'>{domain.description || '未填写领域描述'}</Text>
                    </View>
                    <Text className={`status-pill ${domain.status === 'active' ? 'status-success' : 'status-neutral'}`}>{domain.status === 'active' ? '已启用' : '已暂停'}</Text>
                  </View>
                  <View className='manage-domain-footer'>
                    <Text>{enabled}/{domainSources.length} 个信源启用{domainFailures ? ` · ${domainFailures} 个异常` : ''}</Text>
                    <Text className='link'>管理 ›</Text>
                  </View>
                </View>
              )
            })}
          </View>
        )}
        {error && domains.length > 0 && <View className='notice notice-error'><Text>{error}</Text><Text className='notice-retry' onClick={() => void load()}>重试</Text></View>}
      </View>
    </View>
  )
}
