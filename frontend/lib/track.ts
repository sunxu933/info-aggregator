/**
 * 无感兴趣埋点: 点击阅读原文 / 搜索关键词 / 推荐域反馈。
 *
 * 设计要点:
 * - fire-and-forget: 用 fetch keepalive 发送, 不阻塞跳转, 失败静默
 * - 会话内按 (type, key) 去重, 避免同一篇文章重复计数
 * - 未登录时后端 401, 静默忽略 (catch 里不抛)
 */

const _sessionTracked = new Set<string>()

function _apiBase(): string {
  // 与 lib/api.ts 的 baseURL 保持一致
  return process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api/v1'
}

export type InterestSignalType =
  | 'article_click'
  | 'search'
  | 'rec_accepted'
  | 'rec_dismissed'

export function trackInterest(
  signalType: InterestSignalType,
  opts: { articleId?: number; detail?: Record<string, unknown>; dedupeKey?: string } = {},
): void {
  const key = opts.dedupeKey ?? `${signalType}:${opts.articleId ?? opts.detail?.query ?? ''}`
  if (_sessionTracked.has(key)) return
  _sessionTracked.add(key)

  try {
    void fetch(`${_apiBase()}/interests/track`, {
      method: 'POST',
      credentials: 'include',
      keepalive: true,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        signal_type: signalType,
        article_id: opts.articleId,
        detail: opts.detail,
      }),
    }).catch(() => {
      /* 静默: 埋点失败不影响用户操作 */
    })
  } catch {
    /* 静默 */
  }
}
