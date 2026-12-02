import Taro from '@tarojs/taro'

const KEY = 'info-aggregator.favorites'

export interface FavoriteItem {
  id: number
  title: string
  url: string
  savedAt: string
  domainName?: string | null
  note?: string | null
}

export function isValidHttpUrl(value: string): boolean {
  try {
    const url = new URL(value.trim())
    return (url.protocol === 'https:' || url.protocol === 'http:') && Boolean(url.hostname)
  } catch {
    return false
  }
}

export function listFavorites(): FavoriteItem[] {
  try {
    const stored: unknown = Taro.getStorageSync(KEY)
    if (!Array.isArray(stored)) return []
    return stored.flatMap((entry): FavoriteItem[] => {
      if (!entry || typeof entry !== 'object') return []
      const item = entry as Partial<FavoriteItem>
      if (typeof item.id !== 'number' || !Number.isFinite(item.id) || typeof item.title !== 'string') return []
      return [{
        id: item.id,
        title: item.title,
        url: typeof item.url === 'string' && isValidHttpUrl(item.url) ? item.url : '',
        savedAt: typeof item.savedAt === 'string' ? item.savedAt : '',
        domainName: typeof item.domainName === 'string' ? item.domainName : null,
        note: typeof item.note === 'string' ? item.note : null
      }]
    })
  } catch {
    return []
  }
}

export function searchFavorites(query: string): FavoriteItem[] {
  const keyword = query.trim().toLocaleLowerCase()
  if (!keyword) return listFavorites()
  return listFavorites().filter((item) => (
    [item.title, item.url, item.domainName, item.note]
      .some((value) => value?.toLocaleLowerCase().includes(keyword))
  ))
}

export function isFavorited(articleId: number): boolean {
  return listFavorites().some((item) => item.id === articleId)
}

export function addFavorite(item: Omit<FavoriteItem, 'savedAt'>): FavoriteItem[] {
  const normalizedUrl = item.url.trim()
  if (!isValidHttpUrl(normalizedUrl)) throw new Error('收藏链接必须是有效的 HTTP 或 HTTPS 地址')
  const list = listFavorites().filter((entry) => entry.id !== item.id)
  const next = [{
    ...item,
    title: item.title.trim(),
    url: normalizedUrl,
    note: item.note?.trim() || null,
    savedAt: new Date().toISOString()
  }, ...list]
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
