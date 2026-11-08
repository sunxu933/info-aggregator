import { useState } from 'react'
import { Button, Input, Text, View } from '@tarojs/components'
import Taro from '@tarojs/taro'
import { loginWithPassword, loginWithWechat } from '../../services/auth'
import './index.css'

export default function LoginPage() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPasswordForm, setShowPasswordForm] = useState(false)
  const [loading, setLoading] = useState<'wechat' | 'password' | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function handleWechat() {
    setLoading('wechat')
    setError(null)
    try {
      await loginWithWechat()
      Taro.switchTab({ url: '/pages/home/index' })
    } catch (err) {
      setError(err instanceof Error ? err.message : '微信登录失败，请重试')
    } finally {
      setLoading(null)
    }
  }

  async function handlePassword() {
    if (!username.trim() || !password) {
      setError('请输入帐号和密码')
      return
    }
    setLoading('password')
    setError(null)
    try {
      await loginWithPassword(username, password)
      Taro.switchTab({ url: '/pages/home/index' })
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败，请检查帐号密码')
    } finally {
      setLoading(null)
    }
  }

  return (
    <View className='login-page'>
      <View className='login-hero'>
        <View className='login-logo'>AI</View>
        <Text className='login-title'>AI 资讯精选</Text>
        <Text className='login-sub'>打开即用 · 微信一键登录</Text>
      </View>

      <View className='login-main'>
        <Button className='wx-btn' loading={loading === 'wechat'} onClick={handleWechat}>
          微信一键登录
        </Button>

        {showPasswordForm ? (
          <View className='pwd-form'>
            <Input className='input' placeholder='平台帐号（Web 端注册的帐号）' value={username} onInput={(e) => setUsername(e.detail.value)} />
            <Input className='input' password placeholder='密码' value={password} onInput={(e) => setPassword(e.detail.value)} />
            <Button className='pwd-btn' loading={loading === 'password'} onClick={handlePassword}>登录平台帐号</Button>
          </View>
        ) : (
          <Text className='alt-link' onClick={() => setShowPasswordForm(true)}>
            使用 Web 端帐号密码登录 →
          </Text>
        )}

        {error && <Text className='login-error'>{error}</Text>}
      </View>

      <View className='login-footer'>
        <Text>登录即代表同意将浏览行为用于个性化推荐</Text>
      </View>
    </View>
  )
}
