import { beforeEach, describe, expect, it, vi } from 'vitest'

const h = vi.hoisted(() => ({ storage: new Map<string, unknown>() }))

vi.mock('@tarojs/taro', () => ({
  default: {
    getStorageSync: (key: string) => h.storage.get(key),
    setStorageSync: (key: string, value: unknown) => h.storage.set(key, value)
  }
}))

import {
  addFavorite,
  countFavorites,
  isFavorited,
  isValidHttpUrl,
  listFavorites,
  removeFavorite,
  searchFavorites,
  toggleFavorite
} from './favorites'

const STORAGE_KEY = 'info-aggregator.favorites'

beforeEach(() => {
  h.storage.clear()
})

describe('收藏链接校验', () => {
  it('只接受带主机名的 HTTP 和 HTTPS 链接', () => {
    expect(isValidHttpUrl('https://example.com/a')).toBe(true)
    expect(isValidHttpUrl(' http://example.com/a ')).toBe(true)
    for (const value of ['', 'example.com', 'javascript:alert(1)', 'file:///tmp/a', 'ftp://example.com/a', 'https://']) {
      expect(isValidHttpUrl(value)).toBe(false)
    }
  })

  it('拒绝保存无效链接', () => {
    expect(() => addFavorite({ id: 1, title: 'bad', url: 'javascript:alert(1)' })).toThrow('HTTP')
    expect(listFavorites()).toEqual([])
  })
})

describe('收藏新增、去重与移除', () => {
  it('保存规范化链接和笔记，并按 ID 去重', () => {
    addFavorite({ id: 7, title: ' 第一条 ', url: ' https://example.com/a ', note: ' 待整理 ' })
    addFavorite({ id: 7, title: '更新后的标题', url: 'https://example.com/b', domainName: '领域' })

    const items = listFavorites()
    expect(items).toHaveLength(1)
    expect(items[0]).toMatchObject({ id: 7, title: '更新后的标题', url: 'https://example.com/b', note: null })
    expect(items[0].savedAt).toBeTruthy()
    expect(isFavorited(7)).toBe(true)
    expect(countFavorites()).toBe(1)

    expect(toggleFavorite({ id: 7, title: '不会再添加', url: 'https://example.com/c' }).favorited).toBe(false)
    expect(countFavorites()).toBe(0)
  })

  it('可以移除指定收藏而不影响其他条目', () => {
    addFavorite({ id: 1, title: 'one', url: 'https://example.com/1' })
    addFavorite({ id: 2, title: 'two', url: 'https://example.com/2' })
    expect(removeFavorite(1).map((item) => item.id)).toEqual([2])
  })
})

describe('本地收藏搜索和旧数据兼容', () => {
  it('匹配标题、URL、域名和笔记，且不区分大小写', () => {
    addFavorite({ id: 1, title: 'Product Plan', url: 'https://Docs.Example.com/plan', domainName: '产品', note: 'Quarterly ROADMAP' })
    addFavorite({ id: 2, title: '其他', url: 'https://example.net', note: '无' })

    for (const query of ['product', 'docs.example', '产品', 'roadmap']) {
      expect(searchFavorites(query).map((item) => item.id)).toEqual([1])
    }
    expect(searchFavorites('')).toHaveLength(2)
    expect(searchFavorites('不存在')).toEqual([])
  })

  it('旧收藏缺少 URL 时返回空链接并保留可检索信息', () => {
    h.storage.set(STORAGE_KEY, [
      { id: 9, title: '旧收藏', savedAt: '2026-01-01T00:00:00Z', domainName: '旧领域' },
      { id: 10, title: '危险链接', url: 'javascript:alert(1)', savedAt: '' },
      null,
      { id: 'bad', title: '无效条目' }
    ])

    const items = listFavorites()
    expect(items).toHaveLength(2)
    expect(items[0]).toMatchObject({ id: 9, title: '旧收藏', url: '', domainName: '旧领域', note: null })
    expect(items[1].url).toBe('')
    expect(searchFavorites('旧领域').map((item) => item.id)).toEqual([9])
  })

  it('存储内容损坏时安全返回空列表', () => {
    h.storage.set(STORAGE_KEY, { items: [] })
    expect(listFavorites()).toEqual([])
  })
})
