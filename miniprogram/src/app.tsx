import { useEffect } from 'react'
import type { PropsWithChildren } from 'react'
import Taro from '@tarojs/taro'
import { CLOUD_ENV } from './services/config'
import './app.css'

export default function App({ children }: PropsWithChildren) {
  useEffect(() => {
    // 云托管模式: callContainer 前需完成一次 init (全局仅首次生效)
    if (CLOUD_ENV) Taro.cloud.init({ env: CLOUD_ENV })
  }, [])
  return children
}
