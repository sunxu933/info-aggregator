import { Button, Text, View } from '@tarojs/components'
import './index.css'

interface Props {
  loading?: boolean
  error?: string | null
  empty?: boolean
  emptyTitle?: string
  emptyDescription?: string
  onRetry?: () => void
  actionText?: string
  onAction?: () => void
}

export default function StateView({
  loading,
  error,
  empty,
  emptyTitle = '暂无内容',
  emptyDescription,
  onRetry,
  actionText,
  onAction
}: Props) {
  if (loading) {
    return (
      <View className='state-skeleton' aria-label='内容加载中' aria-busy>
        {[0, 1, 2].map((item) => (
          <View className='skeleton-card' key={item}>
            <View className='skeleton-line skeleton-line-title' />
            <View className='skeleton-line skeleton-line-meta' />
            <View className='skeleton-line' />
            <View className='skeleton-line skeleton-line-short' />
          </View>
        ))}
      </View>
    )
  }
  if (error) {
    return (
      <View className='state-view card' role='alert'>
        <View className='state-illustration state-illustration-error'><Text>!</Text></View>
        <Text className='state-title'>暂时没能加载</Text>
        <Text className='state-description'>{error}</Text>
        {onRetry && <Button className='button button-primary state-action' hoverClass='button-hover' onClick={onRetry}>重新加载</Button>}
      </View>
    )
  }
  if (empty) {
    return (
      <View className='state-view card'>
        <View className='state-illustration'>
          <View className='state-document-line' />
          <View className='state-document-line state-document-line-short' />
          <View className='state-document-line' />
        </View>
        <Text className='state-title'>{emptyTitle}</Text>
        {emptyDescription && <Text className='state-description'>{emptyDescription}</Text>}
        {actionText && onAction && <Button className='button button-secondary state-action' hoverClass='button-hover' onClick={onAction}>{actionText}</Button>}
      </View>
    )
  }
  return null
}
