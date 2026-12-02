import { useState } from 'react'
import { Text, View } from '@tarojs/components'
import Taro, { useDidShow } from '@tarojs/taro'
import { getAuthMethod, redirectToLogin, logout, bindWechat } from '../../services/auth'
import { errorMessage } from '../../services/request'
import { getStoredUser, saveUser } from '../../services/storage'
import { countFavorites } from '../../services/favorites'
import packageJson from '../../../package.json'
import './index.css'

export default function ProfilePage() {
  const [username, setUsername] = useState<string | null>(null)
  const [role, setRole] = useState<string | null>(null)
  const [authMethod, setAuthMethod] = useState<string | null>(null)
  const [favoriteCount, setFavoriteCount] = useState(0)
  const [binding, setBinding] = useState(false)

  useDidShow(() => {
    setFavoriteCount(countFavorites())
    const user = getStoredUser()
    if (!user) {
      redirectToLogin()
      return
    }
    setUsername(user.username)
    setRole(user.role)
    setAuthMethod(getAuthMethod())
  })

  async function handleLogout() {
    const { confirm } = await Taro.showModal({
      title: '退出登录',
      content: '本地收藏会保留，下次登录仍可查看。',
      confirmText: '退出',
      confirmColor: '#B93832'
    })
    if (!confirm) return
    await logout()
    redirectToLogin()
  }

  async function copyAccountId() {
    if (!username) return
    await Taro.setClipboardData({ data: username })
  }

  /** 平台账号登录后绑定微信: 之后这台手机可以微信快捷登录, 仍看到当前账号的内容 */
  async function handleBindWechat() {
    if (binding) return
    setBinding(true)
    try {
      const user = await bindWechat()
      saveUser(user)
      setUsername(user.username)
      setRole(user.role)
      setAuthMethod(getAuthMethod())
      Taro.showToast({ title: '已绑定微信', icon: 'success', duration: 2000 })
    } catch (cause) {
      Taro.showToast({ title: errorMessage(cause), icon: 'none', duration: 2500 })
    } finally {
      setBinding(false)
    }
  }

  const avatar = username?.trim().slice(0, 1).toUpperCase() || '秒'

  return (
    <View className='page profile-page'>
      <View className='container'>
        <View className='profile-hero'>
          <View className='profile-avatar'>{avatar}</View>
          <View className='profile-info'>
            <Text className='profile-name'>{username || '正在读取账号…'}</Text>
            <Text className='profile-sub'>
              {authMethod === 'password' ? '平台账号登录' : '微信快捷登录'}{role === 'admin' ? ' · 管理员' : ''}
            </Text>
          </View>
        </View>

        <View className='profile-reading-card card'>
          <View>
            <Text className='profile-reading-value'>{favoriteCount}</Text>
            <Text className='profile-reading-label'>本机收藏</Text>
          </View>
          <View className='profile-reading-action' hoverClass='pressable-hover' onClick={() => Taro.navigateTo({ url: '/pages/favorites/index' })}>
            查看收藏 <Text>›</Text>
          </View>
        </View>

        <Text className='profile-group-title'>账号与工具</Text>
        <View className='profile-group card'>
          <View className='profile-cell' hoverClass='profile-cell-hover' onClick={() => Taro.navigateTo({ url: '/pages/favorites/index' })}>
            <View className='profile-cell-icon profile-icon-favorite'>藏</View>
            <View className='profile-cell-copy'>
              <Text className='profile-cell-label'>我的收藏</Text>
              <Text className='profile-cell-description'>保存在当前设备，便于稍后阅读</Text>
            </View>
            <Text className='profile-cell-arrow'>›</Text>
          </View>
          <View className='profile-cell' hoverClass='profile-cell-hover' onClick={copyAccountId}>
            <View className='profile-cell-icon profile-icon-account'>号</View>
            <View className='profile-cell-copy'>
              <Text className='profile-cell-label'>复制账号 ID</Text>
              <Text className='profile-cell-description'>用于账号核对与问题反馈</Text>
            </View>
            <Text className='profile-cell-arrow'>›</Text>
          </View>
          {authMethod === 'password' && (
            <View className='profile-cell' hoverClass='profile-cell-hover' onClick={() => void handleBindWechat()}>
              <View className='profile-cell-icon profile-icon-account'>微</View>
              <View className='profile-cell-copy'>
                <Text className='profile-cell-label'>{binding ? '正在绑定…' : '绑定微信'}</Text>
                <Text className='profile-cell-description'>绑定后可用微信快捷登录，并保留当前账号的领域与内容</Text>
              </View>
              <Text className='profile-cell-arrow'>›</Text>
            </View>
          )}
          <View className='profile-cell' hoverClass='profile-cell-hover' onClick={() => Taro.switchTab({ url: '/pages/top20/index' })}>
            <View className='profile-cell-icon profile-icon-push'>任</View>
            <View className='profile-cell-copy'>
              <Text className='profile-cell-label'>采集任务</Text>
              <Text className='profile-cell-description'>查看订阅采集进度与异常</Text>
            </View>
            <Text className='profile-cell-arrow'>›</Text>
          </View>
        </View>

        <View className='profile-logout' hoverClass='profile-cell-hover' onClick={handleLogout}>退出当前账号</View>

        <View className='profile-footer'>
          <Text>秒知零一 · v{packageJson.version}</Text>
          <Text>个人订阅与链接管理工具</Text>
        </View>
      </View>
    </View>
  )
}
