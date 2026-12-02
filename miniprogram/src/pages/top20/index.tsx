import { useRef, useState } from 'react'
import { Text, View } from '@tarojs/components'
import Taro, { useDidShow, usePullDownRefresh } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { api } from '../../services/api'
import { ensureSession, redirectToLogin } from '../../services/auth'
import { errorMessage } from '../../services/request'
import { isSourceFailed, loadWorkspace, type WorkspaceSnapshot } from '../../services/workspace'
import type { TaskItem, TaskStats } from '../../types/api'
import { formatAbsolute } from '../../utils/date'
import './index.css'

type Filter = 'all' | 'active' | 'failed'

const TASK_TYPES: Record<string, string> = {
  discovery: '发现信源',
  fetch: '采集信源',
  scoring: '质量评分',
  translate: '内容翻译'
}
const TASK_STATUSES: Record<string, string> = {
  pending: '等待执行',
  running: '正在执行',
  completed: '已完成',
  failed: '执行失败',
  cancelled: '已取消'
}

function taskResultSummary(task: TaskItem): string | null {
  if (!task.result) return null
  const labels: Record<string, string> = {
    processed: '已处理', saved: '已保存', created: '已新增', skipped: '已跳过', total: '总计'
  }
  const parts = Object.entries(labels).flatMap(([key, label]) => {
    const value = task.result?.[key]
    return typeof value === 'number' ? [`${label} ${value}`] : []
  })
  return parts.length ? parts.join(' · ') : null
}

export default function TasksPage() {
  const [workspace, setWorkspace] = useState<WorkspaceSnapshot>({ domains: [], sources: [], taskStats: null })
  const [tasks, setTasks] = useState<TaskItem[]>([])
  const [filter, setFilter] = useState<Filter>('all')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const initialized = useRef(false)
  const requestId = useRef(0)

  async function load() {
    const sequence = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const [snapshot, taskPage] = await Promise.all([loadWorkspace(true), api.tasks.list()])
      if (sequence !== requestId.current) return
      setWorkspace(snapshot)
      setTasks(taskPage.items)
    } catch (cause) {
      if (sequence === requestId.current) setError(errorMessage(cause))
    } finally {
      if (sequence === requestId.current) setLoading(false)
    }
  }

  async function bootstrap() {
    try {
      await ensureSession()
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

  const stats: TaskStats = workspace.taskStats || {
    total_tasks: 0, pending_tasks: 0, running_tasks: 0, completed_tasks: 0, failed_tasks: 0, avg_duration_seconds: null
  }
  const filteredTasks = tasks.filter((task) => (
    filter === 'all' || (filter === 'active' ? ['pending', 'running'].includes(task.status) : task.status === 'failed')
  ))
  const domainNames = new Map(workspace.domains.map((domain) => [domain.id, domain.name]))
  const sourceNames = new Map(workspace.sources.map((source) => [source.id, source.name]))
  const failedSources = workspace.sources.filter(isSourceFailed)

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero'>
          <Text className='eyebrow'>COLLECTION MONITOR</Text>
          <Text className='hero-title'>采集任务</Text>
          <Text className='hero-subtitle'>查看执行进度和失败原因，及时处理异常信源。</Text>
        </View>

        <View className='metric-grid'>
          <View className='metric-card card'><Text className='metric-value'>{stats.pending_tasks}</Text><Text className='metric-label'>等待执行</Text></View>
          <View className='metric-card card'><Text className='metric-value'>{stats.running_tasks}</Text><Text className='metric-label'>正在执行</Text></View>
          <View className='metric-card card'><Text className={`metric-value ${stats.failed_tasks ? 'metric-danger' : ''}`}>{stats.failed_tasks}</Text><Text className='metric-label'>失败任务</Text></View>
          <View className='metric-card card'><Text className='metric-value'>{stats.completed_tasks}</Text><Text className='metric-label'>已完成</Text></View>
        </View>

        {failedSources.length > 0 && (
          <View className='task-source-warning'>
            <View className='section-heading'>
              <Text className='section-title'>需要关注的信源</Text>
              <Text className='section-note'>{failedSources.length} 个异常</Text>
            </View>
            {failedSources.slice(0, 5).map((source) => (
              <View className='task-source card' key={source.id} onClick={() => Taro.navigateTo({ url: `/pages/domain-manage/index?id=${source.domain_id}` })}>
                <View className='tool-card-copy'>
                  <Text className='tool-card-title'>{source.name}</Text>
                  <Text className='tool-card-description'>{domainNames.get(source.domain_id) || '未分组'} · 连续失败 {source.consecutive_failures ?? 0} 次</Text>
                </View>
                <Text className='link'>去处理 ›</Text>
              </View>
            ))}
          </View>
        )}

        <View className='section-heading'>
          <Text className='section-title'>最近任务</Text>
          <Text className='section-note'>显示最近 {tasks.length} 条</Text>
        </View>
        <View className='segmented' aria-label='任务状态筛选'>
          {([['all', '全部'], ['active', '进行中'], ['failed', '失败']] as const).map(([value, label]) => (
            <View key={value} className={`segmented-item ${filter === value ? 'segmented-item-active' : ''}`} aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}</View>
          ))}
        </View>

        {loading && tasks.length === 0 ? (
          <StateView loading />
        ) : error && tasks.length === 0 ? (
          <StateView error={error} onRetry={() => void load()} />
        ) : filteredTasks.length === 0 ? (
          <StateView empty emptyTitle={filter === 'failed' ? '没有失败任务' : '暂无任务记录'} emptyDescription={filter === 'all' ? '在订阅页点击「立即采集」后，可在这里跟踪任务。' : '可切换到「全部」查看其他任务。'} actionText={filter !== 'all' ? '查看全部' : undefined} onAction={filter !== 'all' ? () => setFilter('all') : undefined} />
        ) : (
          <View className='task-list'>
            {filteredTasks.map((task) => {
              const resultSummary = taskResultSummary(task)
              return (
                <View className='task-card card' key={task.id}>
                  <View className='tool-card-head'>
                    <View className='tool-card-copy'>
                      <Text className='tool-card-title'>{TASK_TYPES[task.task_type] || task.task_type}</Text>
                      <Text className='tool-card-description'>{task.domain_id ? domainNames.get(task.domain_id) || `领域 #${task.domain_id}` : '全部领域'}{task.source_id ? ` · ${sourceNames.get(task.source_id) || `信源 #${task.source_id}`}` : ''}</Text>
                    </View>
                    <Text className={`status-pill ${task.status === 'failed' ? 'status-danger' : task.status === 'completed' ? 'status-success' : 'status-neutral'}`}>{TASK_STATUSES[task.status] || task.status}</Text>
                  </View>
                  <Text className='task-time'>创建于 {formatAbsolute(task.created_at) || task.created_at}</Text>
                  {resultSummary && <Text className='task-result'>{resultSummary}</Text>}
                  {task.error_message && <Text className='task-error'>失败原因：{task.error_message}</Text>}
                </View>
              )
            })}
          </View>
        )}
        {error && tasks.length > 0 && <View className='notice notice-error'><Text>{error}</Text><Text className='notice-retry' onClick={() => void load()}>重试</Text></View>}
      </View>
    </View>
  )
}
