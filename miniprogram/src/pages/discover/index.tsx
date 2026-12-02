import { useState } from 'react'
import { Button, Input, Text, Textarea, View } from '@tarojs/components'
import Taro, { useDidShow } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { addFavorite, isValidHttpUrl, listFavorites, removeFavorite, searchFavorites, type FavoriteItem } from '../../services/favorites'
import { formatAbsolute } from '../../utils/date'
import { openOriginal } from '../../utils/navigation'
import './index.css'

export default function FavoritesTabPage() {
  const [items, setItems] = useState<FavoriteItem[]>([])
  const [query, setQuery] = useState('')
  const [showForm, setShowForm] = useState(false)
  const [title, setTitle] = useState('')
  const [url, setUrl] = useState('')
  const [note, setNote] = useState('')
  const [message, setMessage] = useState<string | null>(null)

  useDidShow(() => {
    setItems(searchFavorites(query))
  })

  function refresh(nextQuery = query) {
    setItems(searchFavorites(nextQuery))
  }

  function changeQuery(value: string) {
    setQuery(value)
    refresh(value)
  }

  function save() {
    if (!title.trim()) {
      setMessage('请填写收藏标题')
      return
    }
    if (!isValidHttpUrl(url)) {
      setMessage('请输入有效的 HTTP 或 HTTPS 链接')
      return
    }
    try {
      const next = addFavorite({
        id: Date.now(),
        title: title.trim(),
        url: url.trim(),
        note: note.trim() || null
      })
      setItems(query ? searchFavorites(query) : next)
      setTitle('')
      setUrl('')
      setNote('')
      setShowForm(false)
      setMessage('已保存到本机收藏')
      Taro.showToast({ title: '收藏已保存', icon: 'success' })
    } catch (cause) {
      setMessage(cause instanceof Error ? cause.message : '保存失败，请检查本机存储空间')
    }
  }

  async function remove(item: FavoriteItem) {
    const { confirm } = await Taro.showModal({
      title: '移出收藏？',
      content: `《${item.title}》将从本机收藏中移除。`,
      confirmText: '移除',
      confirmColor: '#B93832'
    })
    if (!confirm) return
    removeFavorite(item.id)
    refresh()
    Taro.showToast({ title: '已移出收藏', icon: 'none' })
  }

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero favorite-hero'>
          <View>
            <Text className='eyebrow'>MY LINK LIBRARY</Text>
            <Text className='hero-title'>我的收藏</Text>
            <Text className='hero-subtitle'>保存自己的链接和笔记，只在这台设备上检索。</Text>
          </View>
          <Button className='button button-primary favorite-add' onClick={() => { setShowForm(!showForm); setMessage(null) }}>{showForm ? '收起' : '新增'}</Button>
        </View>

        <View className='notice favorite-privacy'>收藏不会上传服务器。清理小程序缓存或更换设备前，请自行备份重要链接。</View>

        {showForm && (
          <View className='favorite-form card'>
            <Text className='section-title'>新增链接</Text>
            <View className='field'>
              <Text className='field-label'>标题</Text>
              <Input className='input' value={title} maxlength={200} placeholder='为这条链接起个名字' placeholderClass='input-placeholder' onInput={(event) => setTitle(event.detail.value)} />
            </View>
            <View className='field'>
              <Text className='field-label'>原文链接</Text>
              <Input className='input' value={url} maxlength={2000} placeholder='https://example.com/article' placeholderClass='input-placeholder' onInput={(event) => setUrl(event.detail.value)} />
            </View>
            <View className='field'>
              <Text className='field-label'>笔记（可选）</Text>
              <Textarea className='favorite-note-input' value={note} maxlength={1000} placeholder='记录用途、要点或待办' placeholderClass='input-placeholder' onInput={(event) => setNote(event.detail.value)} />
            </View>
            <Button className='button button-primary button-block' onClick={save}>保存到本机</Button>
          </View>
        )}
        {message && <View className='notice'><Text>{message}</Text></View>}

        <View className='favorite-search card'>
          <Input className='favorite-search-input' value={query} confirmType='search' maxlength={100} placeholder='搜索标题、链接或笔记' placeholderClass='input-placeholder' onInput={(event) => changeQuery(event.detail.value)} />
          {query && <Button className='favorite-clear' aria-label='清空搜索' onClick={() => changeQuery('')}>×</Button>}
        </View>

        <View className='section-heading'>
          <Text className='section-title'>{query ? `“${query}”的搜索结果` : '全部链接'}</Text>
          <Text className='section-note'>{items.length} 条</Text>
        </View>

        {items.length === 0 ? (
          <StateView
            empty
            emptyTitle={query ? '没有匹配的收藏' : '收藏夹还是空的'}
            emptyDescription={query ? '试试标题、域名或笔记中的其他关键词。' : '点击右上角「新增」，保存第一条自己的链接。'}
            actionText={query ? '清空搜索' : '新增链接'}
            onAction={query ? () => changeQuery('') : () => setShowForm(true)}
          />
        ) : (
          <View className='fav-list'>
            {items.map((item) => (
              <View className='fav-item card' key={item.id}>
                <View className='fav-main' hoverClass='pressable-hover' onClick={() => void openOriginal(item.url)}>
                  {item.domainName && <Text className='fav-domain'>{item.domainName}</Text>}
                  <Text className='fav-title'>{item.title}</Text>
                  <Text className={`fav-url ${!item.url ? 'fav-url-missing' : ''}`}>{item.url || '未保存链接（旧版收藏）'}</Text>
                  {item.note && <Text className='fav-note'>{item.note}</Text>}
                  <Text className='fav-meta'>{item.savedAt ? `收藏于 ${formatAbsolute(item.savedAt) || item.savedAt}` : '旧版本机收藏'}{item.url ? ' · 点击打开原文' : ''}</Text>
                </View>
                <View className='fav-remove' hoverClass='pressable-hover' aria-label={`移除收藏：${item.title}`} onClick={() => void remove(item)}>移除</View>
              </View>
            ))}
          </View>
        )}
        <View className='list-footer'>共 {listFavorites().length} 条本机收藏</View>
      </View>
    </View>
  )
}
