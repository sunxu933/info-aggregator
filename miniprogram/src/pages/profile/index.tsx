import { useState } from 'react'
import { Button, Text, View } from '@tarojs/components'
import Taro, { useDidShow } from '@tarojs/taro'
import { ensureSession, redirectToLogin, logout } from '../../services/auth'
import { getStoredUser } from '../../services/storage'
import { countFavorites } from '../../services/favorites'
import './index.css'

export default function ProfilePage() {
  const [username, setUsername] = useState<string | null>(null)
  const [role, setRole] = useState<string | null>(null)
  const [favoriteCount, setFavoriteCount] = useState(0)

  useDidShow(() => {
    const user = getStoredUser()
    if (!user) {
      redirectToLogin()
      return
    }
    setUsername(user.username)
    setRole(user.role)
    setFavoriteCount(countFavorites())
  })

  async function handleLogout() {
    const { confirm } = await Taro.showModal({ title: '退出登录', content: '确定退出当前账号？' })
    if (!confirm) return
    await logout()
    redirectToLogin()
  }

  function goFavorites() {
    Taro.navigateTo({ url: '/pages/favorites/index' })
  }

  function copyAccountId() {
    if (username) void Taro.setClipboardData({ data: username })
  }

  return (
    <View className='profile-page'>
      <View className='me-hero'>
        <View className='me-row'>
          <View className='me-avatar'>微</View>
          <View className='me-info'>
            <Text className='me-name'>{username ?? '未登录'}</Text>
            <Text className='me-sub'>已通过微信登录{role === 'admin' ? ' · 管理员' : ''}</Text>
          </View>
        </View>
      </View>

      <View className='me-group'>
        <View className='me-cell' onClick={goFavorites}>
          <View className='cell-ic fav'>★</View>
          <Text className='cell-label'>本地收藏</Text>
          <Text className='cell-count'>{favoriteCount} 篇</Text>
          <Text className='cell-arrow'>›</Text>
        </View>
        <View className='me-cell' onClick={copyAccountId}>
          <View className='cell-ic id'>🆔</View>
          <Text className='cell-label'>复制账号 ID</Text>
          <Text className='cell-arrow'>›</Text>
        </View>
      </View>

      <View className='me-group'>
        <View className='me-cell'>
          <View className='cell-ic push'>🔔</View>
          <Text className='cell-label'>每日精选推送</Text>
          <Text className='cell-note'>即将上线</Text>
        </View>
        <View className='me-cell' onClick={handleLogout}>
          <View className='cell-ic out'>⎋</View>
          <Text className='cell-label out-label'>退出登录</Text>
          <Text className='cell-arrow'>›</Text>
        </View>
      </View>

      <View className='me-footer'>
        <Text>AI 资讯聚合 · v1.0.0</Text>
        <Text className='sub'>数据来源：自有采集管道 + 微信读书通道</Text>
      </View>

      <Button className='hidden-btn' style={{ display: 'none' }} />
      <Text className='hidden-text'>{favoriteCount >= 0 ? '' : ''}</Text>
    </View>
  )
}
