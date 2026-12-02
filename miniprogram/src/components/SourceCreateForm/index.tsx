import { useState } from 'react'
import { Button, Input, Text, View } from '@tarojs/components'
import { api } from '../../services/api'
import { isValidHttpUrl } from '../../services/favorites'
import { errorMessage } from '../../services/request'
import type { ManagedSource } from '../../types/api'
import './index.css'

interface Props {
  domainId: number
  onCreated: (source: ManagedSource) => void
}

export default function SourceCreateForm({ domainId, onCreated }: Props) {
  const [expanded, setExpanded] = useState(false)
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [rssUrl, setRssUrl] = useState('')
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<string | null>(null)

  async function submit() {
    if (saving) return
    if (!name.trim()) {
      setMessage('请填写便于识别的信源名称')
      return
    }
    if (!isValidHttpUrl(url) || (rssUrl.trim() && !isValidHttpUrl(rssUrl))) {
      setMessage('网站和 RSS 地址必须是有效的 HTTP 或 HTTPS 链接')
      return
    }
    setSaving(true)
    setMessage(null)
    try {
      const source = await api.sources.create({
        domain_id: domainId,
        name: name.trim(),
        url: url.trim(),
        rss_url: rssUrl.trim() || undefined
      })
      onCreated(source)
      setName('')
      setUrl('')
      setRssUrl('')
      setExpanded(false)
      setMessage('信源已添加，可返回订阅页手动采集')
    } catch (cause) {
      setMessage(errorMessage(cause))
    } finally {
      setSaving(false)
    }
  }

  return (
    <View className='source-create'>
      <Button className='button button-secondary button-block' onClick={() => { setExpanded(!expanded); setMessage(null) }}>{expanded ? '收起手动添加' : '手动添加网站 / RSS'}</Button>
      {expanded && (
        <View className='source-create-form'>
          <View className='field'>
            <Text className='field-label'>信源名称</Text>
            <Input className='input' value={name} maxlength={200} placeholder='例如：我的技术博客' placeholderClass='input-placeholder' onInput={(event) => setName(event.detail.value)} />
          </View>
          <View className='field'>
            <Text className='field-label'>网站地址</Text>
            <Input className='input' value={url} maxlength={500} placeholder='https://example.com' placeholderClass='input-placeholder' onInput={(event) => setUrl(event.detail.value)} />
          </View>
          <View className='field'>
            <Text className='field-label'>RSS 地址（可选）</Text>
            <Input className='input' value={rssUrl} maxlength={500} placeholder='https://example.com/feed.xml' placeholderClass='input-placeholder' onInput={(event) => setRssUrl(event.detail.value)} />
          </View>
          <Button className='button button-primary button-block' loading={saving} disabled={saving} onClick={() => void submit()}>保存信源</Button>
        </View>
      )}
      {message && <Text className='source-create-message'>{message}</Text>}
    </View>
  )
}
