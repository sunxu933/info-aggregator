import Taro from '@tarojs/taro'

export function openArticle(articleId: number): void {
  Taro.navigateTo({ url: `/pages/article/index?id=${articleId}` })
}

export async function openOriginal(url: string): Promise<void> {
  if (!url) {
    await Taro.showToast({ title: '当前内容没有原文链接', icon: 'none' })
    return
  }
  const result = await Taro.showActionSheet({
    itemList: ['打开原文（需配置业务域名）', '复制原文链接']
  })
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

export function selectDomainForHome(domainId: number): void {
  Taro.setStorageSync('info-aggregator.pending-domain', domainId)
  Taro.switchTab({ url: '/pages/home/index' })
}
