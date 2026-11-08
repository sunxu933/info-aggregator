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

  function remove(id: number) {
    setItems(removeFavorite(id))
    Taro.showToast({ title: '已移除收藏', icon: 'none' })
  }

  return (
    <View className='fav-page'>
      <StateView
        loading={false}
        empty={items.length === 0}
        emptyTitle='还没有收藏'
        emptyDescription='在文章详情页点收藏即可保存到本机'
      />
      <View className='fav-list'>
        {items.map((item) => (
          <View key={item.id} className='fav-item'>
            <View className='fav-main' onClick={() => openArticle(item.id)}>
              <Text className='fav-title'>{item.title}</Text>
              <Text className='fav-meta'>
                {item.domainName ? `${item.domainName} · ` : ''}收藏于 {formatAbsolute(item.savedAt)}
              </Text>
            </View>
            <Text className='fav-remove' onClick={() => remove(item.id)}>移除</Text>
          </View>
        ))}
      </View>
    </View>
  )
}
