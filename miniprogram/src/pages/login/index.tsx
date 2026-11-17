import { useState } from 'react'
import { Button, Input, Text, View } from '@tarojs/components'
import Taro from '@tarojs/taro'
import { loginWithPassword, loginWithWechat } from '../../services/auth'
import { errorMessage } from '../../services/request'
import './index.css'

export default function LoginPage() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPasswordForm, setShowPasswordForm] = useState(false)
  const [loading, setLoading] = useState<'wechat' | 'password' | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function handleWechat() {
    if (loading) return
    setLoading('wechat')
    setError(null)
    try {
      await loginWithWechat()
      Taro.switchTab({ url: '/pages/home/index' })
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setLoading(null)
    }
  }

  async function handlePassword() {
    if (loading) return
    if (!username.trim() || !password) {
      setError('请输入平台账号和密码')
      return
    }
    setLoading('password')
    setError(null)
    try {
      await loginWithPassword(username, password)
      Taro.switchTab({ url: '/pages/home/index' })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '登录失败，请检查账号密码')
    } finally {
      setLoading(null)
    }
  }

  return (
    <View className='login-page'>
      <View className='login-hero'>
        <View className='login-logo'>秒</View>
        <Text className='login-title'>秒知零一</Text>
        <Text className='login-subtitle'>聚合关注领域，发现高质量内容</Text>
        <View className='login-highlights'>
          <Text>每日精选</Text><Text>质量评分</Text><Text>政策跟踪</Text>
        </View>
      </View>

      <View className='login-panel card'>
        <Text className='login-panel-title'>欢迎回来</Text>
        <Text className='login-panel-description'>登录后同步你的领域与个性化推荐</Text>
        <Button className='button login-wechat-button button-block' loading={loading === 'wechat'} disabled={loading === 'password'} hoverClass='button-hover' onClick={handleWechat}>
          微信一键登录
        </Button>

        {showPasswordForm ? (
          <View className='login-password-form'>
            <View className='login-form-divider'><Text>或使用平台账号</Text></View>
            <View className='field'>
              <Text className='field-label'>平台账号</Text>
              <Input className='input' placeholder='Web 端注册的账号' placeholderClass='input-placeholder' value={username} maxlength={100} onInput={(event) => setUsername(event.detail.value)} />
            </View>
            <View className='field'>
              <Text className='field-label'>密码</Text>
              <Input className='input' password placeholder='请输入密码' placeholderClass='input-placeholder' value={password} confirmType='done' onInput={(event) => setPassword(event.detail.value)} onConfirm={handlePassword} />
            </View>
            <Button className='button button-primary button-block' loading={loading === 'password'} disabled={loading === 'wechat'} hoverClass='button-hover' onClick={handlePassword}>登录</Button>
          </View>
        ) : (
          <Button className='button button-ghost button-block login-alternative' disabled={loading !== null} onClick={() => { setError(null); setShowPasswordForm(true) }}>
            使用平台账号登录
          </Button>
        )}

        {error && <View className='notice notice-error login-error' role='alert'>{error}</View>}
      </View>

      <View className='login-footer'>
        <Text>登录后，阅读、搜索与评价行为将用于优化你的个人推荐</Text>
      </View>
    </View>
  )
}
