import { useState } from 'react'
import { Text, View } from '@tarojs/components'
import Taro, { useDidShow } from '@tarojs/taro'
import StateView from '../../components/StateView'
import { listFavorites, removeFavorite, type FavoriteItem } from '../../services/favorites'
import { formatAbsolute } from '../../utils/date'
import { openArticle } from '../../utils/navigation'
import './index.css'

export default function FavoritesPage() {
  const [items, setItems] = useState<FavoriteItem[]>([])

  useDidShow(() => {
    setItems(listFavorites())
  })

  async function remove(item: FavoriteItem) {
    const { confirm } = await Taro.showModal({
      title: '移出收藏？',
      content: `《${item.title}》将从本机收藏中移除。`,
      confirmText: '移除',
      confirmColor: '#B93832'
    })
    if (!confirm) return
    setItems(removeFavorite(item.id))
    Taro.showToast({ title: '已移出收藏', icon: 'none' })
  }

  return (
    <View className='page'>
      <View className='container'>
        <View className='hero'>
          <Text className='eyebrow'>稍后再读</Text>
          <Text className='hero-title'>我的收藏</Text>
          <Text className='hero-subtitle'>内容保存在当前设备，共 {items.length} 篇</Text>
        </View>

        {items.length === 0 ? (
          <StateView
            empty
            emptyTitle='还没有收藏内容'
            emptyDescription='阅读文章时点击底部“收藏”，即可加入本机稍后读清单。'
            actionText='去精选看看'
            onAction={() => Taro.switchTab({ url: '/pages/home/index' })}
          />
        ) : (
          <View className='fav-list'>
            {items.map((item) => (
              <View key={item.id} className='fav-item card'>
                <View className='fav-main' hoverClass='pressable-hover' onClick={() => openArticle(item.id)}>
                  {item.domainName && <Text className='fav-domain'>{item.domainName}</Text>}
                  <Text className='fav-title'>{item.title}</Text>
                  <Text className='fav-meta'>收藏于 {formatAbsolute(item.savedAt) || item.savedAt}</Text>
                </View>
                <View className='fav-remove' hoverClass='pressable-hover' aria-label={`移除收藏：${item.title}`} onClick={() => remove(item)}>移除</View>
              </View>
            ))}
            <View className='list-footer'>收藏仅保存在本机，清理缓存前请注意备份</View>
          </View>
        )}
      </View>
    </View>
  )
}
