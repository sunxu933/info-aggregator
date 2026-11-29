/**
 * 已读文章的本地标记: 标题变灰帮用户扫出"没看过的"。
 * 只存 id 列表 (上限 500, LRU), 不上后端 —— 设备各自独立。
 */
const KEY = 'visited-articles'
const MAX = 500

function read(): number[] {
  try {
    const raw = localStorage.getItem(KEY)
    const list = raw ? (JSON.parse(raw) as unknown) : []
    return Array.isArray(list) ? (list as number[]) : []
  } catch {
    return []
  }
}

export function isVisitedArticle(id: number): boolean {
  if (typeof window === 'undefined') return false
  return read().includes(id)
}

export function markArticleVisited(id: number): void {
  if (typeof window === 'undefined') return
  try {
    const list = read().filter((x) => x !== id)
    list.unshift(id)
    localStorage.setItem(KEY, JSON.stringify(list.slice(0, MAX)))
  } catch {
    /* 存储满/隐私模式等, 静默 */
  }
}
