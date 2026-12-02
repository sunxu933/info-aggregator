import { useRouter } from '@tarojs/taro'
import { View, WebView } from '@tarojs/components'
import StateView from '../../components/StateView'
import { isValidHttpUrl } from '../../services/favorites'

export default function WebviewPage() {
  const { params } = useRouter()
  const url = decodeURIComponent(params.url || '')
  if (!isValidHttpUrl(url) || !url.toLocaleLowerCase().startsWith('https://')) {
    return (
      <View className='page page-no-tab'>
        <View className='container'><StateView empty emptyTitle='无法打开链接' emptyDescription='原文地址无效，或不是受支持的 HTTPS 链接。' /></View>
      </View>
    )
  }
  return <WebView src={url} />
}
