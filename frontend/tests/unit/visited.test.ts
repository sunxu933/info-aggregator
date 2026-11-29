import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { isVisitedArticle, markArticleVisited } from '@/lib/visited'

let store: Record<string, string>

beforeEach(() => {
  store = {}
  // lib/visited 以 `typeof window === 'undefined'` 短路, 两个全局都要给
  vi.stubGlobal('window', {})
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store[k] ?? null,
    setItem: (k: string, v: string) => {
      store[k] = v
    },
    removeItem: (k: string) => {
      delete store[k]
    },
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('visited 标记', () => {
  it('标记后可查询, 未标记返回 false', () => {
    markArticleVisited(42)
    expect(isVisitedArticle(42)).toBe(true)
    expect(isVisitedArticle(43)).toBe(false)
  })

  it('重复标记去重, 新的排前面', () => {
    markArticleVisited(1)
    markArticleVisited(2)
    markArticleVisited(1)
    expect(JSON.parse(store['visited-articles'])).toEqual([1, 2])
  })

  it('脏数据不抛错, 视为未读', () => {
    store['visited-articles'] = 'not-json'
    expect(isVisitedArticle(1)).toBe(false)
  })

  it('列表截断到 500 条', () => {
    for (let i = 1; i <= 510; i++) {
      markArticleVisited(i)
    }
    const list = JSON.parse(store['visited-articles']) as number[]
    expect(list.length).toBe(500)
    expect(list[0]).toBe(510)
    expect(list).not.toContain(1)
  })
})
