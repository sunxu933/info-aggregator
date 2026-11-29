'use client'

import { useEffect } from 'react'

/**
 * 客户端页标题: 此前所有页面共用一个 <title>, 切页签分不清在哪页。
 * 客户端页面 (app router) 不能导出 metadata, 用 effect 统一设置。
 */
export function PageTitle({ title }: { title?: string }) {
  useEffect(() => {
    document.title = title ? `${title} · IA秒知零一` : 'IA秒知零一 · 信息聚合平台'
  }, [title])
  return null
}
