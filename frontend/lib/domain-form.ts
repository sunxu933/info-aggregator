/**
 * 领域表单的纯逻辑 (从 domain-form-fields.tsx 拆出): 关键词串 ↔ 权重字典。
 * 拆出来的直接原因: 单测 (vitest/vite) 导入含 JSX 的 .tsx 需要 esbuild
 * 覆写 tsconfig 的 jsx: preserve, vite 7 下不可靠 —— 纯 TS 文件没有这个问题。
 */

/**
 * 受控表单字段值，供 DomainFormFields 与父组件通信使用。
 */
export interface DomainFormValues {
  name: string
  description: string
  /** 原始关键词字符串，例如 "AI:0.9, BIM:0.7"。由父组件负责解析为 dict。 */
  keywordsInput: string
  status: string
}

/**
 * 将 "AI:0.9, BIM, 智慧城市:0.7" 形式的关键词字符串解析为 {term: weight}。
 * 未指定权重的默认为 1.0；非法权重会被忽略。
 * 空字符串返回 undefined（让后端走默认逻辑）。
 */
export function parseKeywordsInput(input: string): Record<string, number> | undefined {
  const trimmed = input.trim()
  if (!trimmed) return undefined

  const result: Record<string, number> = {}
  trimmed
    .split(/[,，]/)
    .map((k) => k.trim())
    .filter(Boolean)
    .forEach((k) => {
      const [kw, w] = k.split(/[:：]/).map((s) => s.trim())
      const weight = w ? Number(w) : 1.0
      if (kw && !Number.isNaN(weight)) {
        result[kw] = weight
      }
    })

  return Object.keys(result).length > 0 ? result : undefined
}

/**
 * 将后端返回的 {term: weight} 字典格式化为 "AI:0.9, BIM:0.7" 字符串，
 * 按权重降序排列。用于编辑模式预填表单。
 */
export function formatKeywordsForInput(
  keywords: Record<string, number> | null | undefined,
): string {
  if (!keywords || typeof keywords !== 'object') return ''
  return Object.entries(keywords)
    .sort(([, a], [, b]) => b - a)
    .map(([term, weight]) => `${term}:${weight}`)
    .join(', ')
}

/**
 * 创建/编辑领域的初始状态。创建时为空，编辑时填充已有数据。
 */
export function createInitialValues(
  init?: Partial<DomainFormValues>,
): DomainFormValues {
  return {
    name: init?.name ?? '',
    description: init?.description ?? '',
    keywordsInput: init?.keywordsInput ?? '',
    status: init?.status ?? 'active',
  }
}
