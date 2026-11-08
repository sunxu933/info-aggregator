import { useRouter } from '@tarojs/taro'
import { WebView } from '@tarojs/components'

export default function WebviewPage() {
  const { params } = useRouter()
  const url = decodeURIComponent(params.url || '')
  if (!url) {
    return null
  }
  return <WebView src={url} />
}
