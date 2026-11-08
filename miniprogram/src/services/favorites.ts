/** 本地收藏夹：小程序端收藏目前为本地存储（后续版本同步云端）。 */
import Taro from '@tarojs/taro'

const KEY = 'info-aggregator.favorites'

export interface FavoriteItem {
  id: number
  title: string
  savedAt: string
  domainName?: string | null
}

export function listFavorites(): FavoriteItem[] {
  try {
    return Taro.getStorageSync(KEY) || []
  } catch {
    return []
  }
}

export function isFavorited(articleId: number): boolean {
  return listFavorites().some((item) => item.id === articleId)
}

export function addFavorite(item: Omit<FavoriteItem, 'savedAt'>): FavoriteItem[] {
  const list = listFavorites().filter((entry) => entry.id !== item.id)
  const next = [{ ...item, savedAt: new Date().toISOString() }, ...list]
  Taro.setStorageSync(KEY, next)
  return next
}

export function removeFavorite(articleId: number): FavoriteItem[] {
  const next = listFavorites().filter((entry) => entry.id !== articleId)
  Taro.setStorageSync(KEY, next)
  return next
}

export function toggleFavorite(item: Omit<FavoriteItem, 'savedAt'>): { favorited: boolean; list: FavoriteItem[] } {
  if (isFavorited(item.id)) {
    return { favorited: false, list: removeFavorite(item.id) }
  }
  return { favorited: true, list: addFavorite(item) }
}

export function countFavorites(): number {
  return listFavorites().length
}
