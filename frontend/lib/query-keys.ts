import type { QueryClient } from '@tanstack/react-query'

/**
 * 展示领域列表的全部 react-query 缓存键。创建/编辑/删除领域后必须逐一失效
 * —— 历史上弹窗只失效 ['domains']，而各页面实际用的键都不叫这个名字
 * （react-query 前缀匹配按第一个元素比对），导致"已创建"提示后列表纹丝不动。
 */
export const DOMAIN_LIST_KEYS: ReadonlyArray<readonly unknown[]> = [
  ['settings-domains'],
  ['settings-domains-meta'],
  ['settings-domains-tasks'],
  ['home-domains'],
  ['domains-daily'],
  ['search-domains'],
]

/** 创建/编辑/删除领域后调用：刷新所有展示领域列表的缓存。 */
export function invalidateDomainLists(queryClient: QueryClient): void {
  for (const key of DOMAIN_LIST_KEYS) {
    void queryClient.invalidateQueries({ queryKey: key })
  }
}
