import Taro from '@tarojs/taro'
import { isValidHttpUrl } from '../services/favorites'

export async function openOriginal(url: string): Promise<void> {
  if (!url) {
    await Taro.showToast({ title: '这条收藏未保存原文链接', icon: 'none' })
    return
  }
  if (!isValidHttpUrl(url)) {
    await Taro.showToast({ title: '链接格式无效，仅支持 HTTP 或 HTTPS', icon: 'none' })
    return
  }
  let result: Taro.showActionSheet.SuccessCallbackResult
  try {
    result = await Taro.showActionSheet({
      itemList: ['打开原文（需配置业务域名）', '复制原文链接']
    })
  } catch {
    return
  }
  if (result.tapIndex === 1) {
    await Taro.setClipboardData({ data: url })
    return
  }
  if (!/^https:\/\//i.test(url)) {
    await Taro.showToast({ title: '仅支持打开 HTTPS 原文，已为你复制链接', icon: 'none', duration: 2500 })
    await Taro.setClipboardData({ data: url })
    return
  }
  await Taro.navigateTo({ url: `/pages/webview/index?url=${encodeURIComponent(url)}` })
}
