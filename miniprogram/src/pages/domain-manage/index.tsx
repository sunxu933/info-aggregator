import { useState } from 'react'
import { Button, Input, Switch, Text, View } from '@tarojs/components'
import Taro, { useDidShow } from '@tarojs/taro'
import StateView from '../../components/StateView'
import SourceCreateForm from '../../components/SourceCreateForm'
import { api } from '../../services/api'
import { errorMessage } from '../../services/request'
import type { Domain, ManagedSource } from '../../types/api'
import './index.css'

/** 领域管理: 信息编辑 / 关键词增删 / 启停 / 重新发现信源 / 信源启停 */
export default function DomainManagePage() {
  const [domainId, setDomainId] = useState<number | null>(null)
  const [domain, setDomain] = useState<Domain | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [keywords, setKeywords] = useState<Record<string, number>>({})
  const [newKeyword, setNewKeyword] = useState('')
  const [sources, setSources] = useState<ManagedSource[]>([])
  const [sourcesLoading, setSourcesLoading] = useState(false)
  const [busy, setBusy] = useState<'save' | 'discover' | 'delete' | 'keyword' | 'suggest' | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [dirty, setDirty] = useState(false)

  useDidShow(() => {
    const instance = Taro.getCurrentInstance()
    const id = Number(instance.router?.params?.id)
    if (!id) {
      setError('缺少领域 ID')
      setLoading(false)
      return
    }
    void load(id)
  })

  async function load(id: number) {
    setDomainId(id)
    setLoading(true)
    setError(null)
    try {
      const [detail, sourcePage] = await Promise.all([
        api.domains.get(id),
        api.sources.listByDomain(id).catch(() => null)
      ])
      setDomain(detail)
      setName(detail.name)
      setDescription(detail.description || '')
      setKeywords(detail.keywords || {})
      setSources(sourcePage?.items || [])
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setSourcesLoading(false)
      setLoading(false)
    }
  }

  function markDirty() {
    setDirty(true)
    setMessage(null)
  }

  async function saveDomain(statusOverride?: string) {
    if (!domainId || busy) return
    const trimmed = name.trim()
    if (trimmed.length < 2) {
      setMessage('领域名称至少 2 个字符')
      return
    }
    setBusy('save')
    setMessage(null)
    try {
      const updated = await api.domains.update(domainId, {
        name: trimmed,
        description: description.trim(),
        keywords,
        ...(statusOverride ? { status: statusOverride } : {})
      })
      setDomain(updated)
      setDirty(false)
      setMessage(statusOverride
        ? statusOverride === 'active' ? '领域已启用' : '领域已停用'
        : '配置已保存')
      Taro.showToast({ title: '已保存', icon: 'success', duration: 1500 })
    } catch (cause) {
      setMessage(errorMessage(cause))
    } finally {
      setBusy(null)
    }
  }

  async function toggleDomainStatus(checked: boolean) {
    await saveDomain(checked ? 'active' : 'paused')
  }

  async function addKeyword() {
    const word = newKeyword.trim()
    if (!word) return
    if (keywords[word] !== undefined) {
      setMessage(`关键词「${word}」已存在`)
      return
    }
    const next = { ...keywords, [word]: 1.0 }
    setKeywords(next)
    setNewKeyword('')
    setDirty(true)
    // 关键词改动直接保存, 减少一次手动保存
    if (domainId) {
      setBusy('keyword')
      try {
        await api.domains.update(domainId, { keywords: next })
        setMessage(`关键词「${word}」已添加`)
      } catch (cause) {
        setKeywords(keywords)
        setMessage(errorMessage(cause))
      } finally {
        setBusy(null)
      }
    }
  }

  async function removeKeyword(word: string) {
    const next = { ...keywords }
    delete next[word]
    setKeywords(next)
    setDirty(true)
    if (domainId) {
      setBusy('keyword')
      try {
        await api.domains.update(domainId, { keywords: next })
        setMessage(`关键词「${word}」已删除`)
      } catch (cause) {
        setKeywords(keywords)
        setMessage(errorMessage(cause))
      } finally {
        setBusy(null)
      }
    }
  }

  async function rediscover() {
    if (!domainId || busy) return
    setBusy('discover')
    setMessage(null)
    try {
      await api.domains.discover(domainId)
      setMessage('信源发现已启动：系统将搜索该领域的 RSS/站点并验证入库，内容随后陆续出现（约 1~2 小时）。')
    } catch (cause) {
      setMessage(errorMessage(cause))
    } finally {
      setBusy(null)
    }
  }

  /** AI 生成关键词: DeepSeek 按名称+描述建议, 合并进现有关键词并保存 */
  async function suggestKeywords() {
    if (busy) return
    const trimmed = name.trim()
    if (trimmed.length < 2) {
      setMessage('请先填写领域名称（至少 2 字）再生成关键词')
      return
    }
    setBusy('suggest')
    setMessage(null)
    try {
      const result = await api.domains.suggestKeywords(trimmed, description.trim(), 10)
      const merged = { ...keywords }
      let added = 0
      for (const [word, weight] of Object.entries(result.keywords)) {
        if (merged[word] === undefined) {
          merged[word] = weight
          added += 1
        }
      }
      if (domainId && added > 0) {
        await api.domains.update(domainId, { keywords: merged })
      }
      setKeywords(merged)
      setDirty(added === 0 ? dirty : false)
      setMessage(
        added > 0
          ? `AI 生成了 ${result.count} 个关键词，新增 ${added} 个并已保存`
          : 'AI 生成的关键词与现有关键词重复，未做变更'
      )
    } catch (cause) {
      setMessage(errorMessage(cause))
    } finally {
      setBusy(null)
    }
  }

  async function deleteDomain() {
    if (!domainId || busy) return
    setBusy('delete')
    try {
      await api.domains.remove(domainId)
      Taro.showToast({ title: '领域已删除', icon: 'success', duration: 1500 })
      setTimeout(() => Taro.navigateBack(), 800)
    } catch (cause) {
      setMessage(errorMessage(cause))
      setBusy(null)
    }
  }

  function confirmDelete() {
    if (busy) return
    Taro.showModal({
      title: '删除领域',
      content: `删除「${name}」将同时停用其下信源。确定删除？`,
      confirmColor: '#DC2626',
      success: (res) => { if (res.confirm) void deleteDomain() }
    })
  }

  async function toggleSource(source: ManagedSource, checked: boolean) {
    setSources((current) => current.map(
      (item) => (item.id === source.id ? { ...item, is_active: checked } : item)
    ))
    try {
      await api.sources.update(source.id, { is_active: checked })
    } catch (cause) {
      setSources((current) => current.map(
        (item) => (item.id === source.id ? { ...item, is_active: !checked } : item)
      ))
      Taro.showToast({ title: errorMessage(cause), icon: 'none', duration: 2500 })
    }
  }

  if (loading) {
    return (
      <View className='page'>
        <View className='container'><StateView loading /></View>
      </View>
    )
  }
  if (error || !domain) {
    return (
      <View className='page'>
        <View className='container'><StateView error={error || '领域不存在'} onRetry={() => domainId && load(domainId)} /></View>
      </View>
    )
  }

  const keywordEntries = Object.entries(keywords)
  const activeSourceCount = sources.filter((item) => item.is_active).length

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero'>
          <Text className='eyebrow'>领域管理</Text>
          <Text className='hero-title'>{domain.name}</Text>
          <Text className='hero-subtitle'>
            {activeSourceCount}/{sources.length} 个信源启用中
          </Text>
        </View>

        {message && <View className='notice'><Text>{message}</Text></View>}

        <View className='dm-card card'>
          <Text className='section-title'>基本信息</Text>
          <View className='field'>
            <Text className='field-label'>领域名称</Text>
            <Input className='input' value={name} maxlength={100}
              placeholderClass='input-placeholder'
              onInput={(event) => { setName(event.detail.value); markDirty() }} />
          </View>
          <View className='field'>
            <Text className='field-label'>描述</Text>
            <Input className='input' value={description} maxlength={500}
              placeholder='该领域关注的范围与重点（可选）'
              placeholderClass='input-placeholder'
              onInput={(event) => { setDescription(event.detail.value); markDirty() }} />
          </View>
          <View className='dm-row'>
            <Text className='field-label'>启用领域</Text>
            <Switch
              checked={domain.status === 'active'}
              onChange={(event) => void toggleDomainStatus(event.detail.value)}
            />
          </View>
          <Button
            className='button button-primary button-block'
            loading={busy === 'save'}
            disabled={!dirty || busy !== null}
            hoverClass='button-hover'
            onClick={() => void saveDomain()}
          >保存修改</Button>
        </View>

        <View className='dm-card card'>
          <Text className='section-title'>领域关键词</Text>
          <Text className='dm-tip'>用于采集结果的相关性评分，可按自己的关注重点调整</Text>
          <Button
            className='button button-secondary button-block dm-suggest'
            loading={busy === 'suggest'}
            disabled={busy !== null}
            hoverClass='button-hover'
            onClick={() => void suggestKeywords()}
          >✨ AI 自动生成关键词</Button>
          {keywordEntries.length > 0 && (
            <View className='dm-keywords'>
              {keywordEntries.map(([word, weight]) => (
                <View className='dm-keyword' key={word} hoverClass='pressable-hover' onClick={() => void removeKeyword(word)}>
                  <Text>{word}</Text>
                  <Text className='dm-keyword-weight'>×{weight}</Text>
                  <Text className='dm-keyword-remove'>×</Text>
                </View>
              ))}
            </View>
          )}
          <View className='dm-keyword-add'>
            <Input className='input' value={newKeyword} maxlength={40}
              placeholder='添加关键词，如：机器人、人形机器人'
              placeholderClass='input-placeholder'
              onInput={(event) => setNewKeyword(event.detail.value)}
              onConfirm={() => void addKeyword()} />
            <Button className='button button-secondary' loading={busy === 'keyword'}
              disabled={!newKeyword.trim() || busy !== null}
              onClick={() => void addKeyword()}>添加</Button>
          </View>
          {keywordEntries.length > 0 && (
            <Text className='dm-tip'>点击关键词可删除；权重默认 1.0（评分器自动使用）</Text>
          )}
        </View>

        <View className='dm-card card'>
          <Text className='section-title'>信源管理</Text>
          {sourcesLoading ? (
            <StateView loading />
          ) : sources.length === 0 ? (
            <Text className='dm-tip'>还没有信源。点击下方「重新发现信源」，系统会自动搜索并验证该领域的信息源。</Text>
          ) : (
            <>
              <Text className='dm-tip'>关闭不需要的源后，系统将不再对它执行采集。</Text>
              <View className='dm-sources'>
                {sources.map((source) => (
                  <View className='dm-source' key={source.id}>
                    <View className='dm-source-info'>
                      <Text className='dm-source-name'>{source.name}</Text>
                      <Text className='dm-source-url'>{source.rss_url || source.url}</Text>
                    </View>
                    <Switch checked={source.is_active} onChange={(event) => void toggleSource(source, event.detail.value)} />
                  </View>
                ))}
              </View>
              {sources.length >= 100 && (
                <Text className='dm-tip'>仅显示前 100 个信源</Text>
              )}
            </>
          )}
          <SourceCreateForm domainId={domain.id} onCreated={(source) => setSources((current) => [...current, source])} />
          <Button
            className='button button-secondary button-block dm-discover'
            loading={busy === 'discover'}
            disabled={busy !== null}
            hoverClass='button-hover'
            onClick={() => void rediscover()}
          >自动发现信源</Button>
        </View>

        <View className='dm-card card dm-danger'>
          <Text className='section-title'>危险操作</Text>
          <Button
            className='button button-ghost button-block dm-delete'
            loading={busy === 'delete'}
            disabled={busy !== null}
            onClick={confirmDelete}
          >删除该领域</Button>
        </View>
      </View>
    </View>
  )
}
