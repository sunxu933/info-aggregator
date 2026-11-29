/**
 * 正文快照的白名单净化 —— 详情页 dangerouslySetInnerHTML 前必经。
 *
 * 此前的正则方案在静态验证里 7 种写法漏过 6 种（斜杠分隔的 /onerror、
 * 未加引号/实体编码的 javascript:、未闭合的 iframe），只是靠入库时
 * trafilatura 输出干净才没出事。改用 DOMPurify：它在真实 DOM 解析后
 * 再序列化，属性分隔符、引号、实体编码等绕过面全部消失。
 */
import DOMPurify from 'dompurify'

// afterSanitizeAttributes 钩子全局注册一次: 链接一律新窗口打开, 图片懒加载;
// 图片 src 只允许 http(s)/站内相对 —— DOMPurify 默认对 img 放行 data: URI
// (单测实证), 比旧正则方案弱, 这里显式堵上
DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  const el = node as Element
  if (el.tagName === 'A') {
    el.setAttribute('target', '_blank')
    el.setAttribute('rel', 'noopener noreferrer')
  }
  if (el.tagName === 'IMG') {
    const src = (el.getAttribute('src') || '').trim()
    if (src && !/^(https?:|\/)/i.test(src)) {
      el.removeAttribute('src')
    }
    el.setAttribute('loading', 'lazy')
  }
})

/**
 * 净化富文本 HTML。DOMPurify 默认配置即拒绝 script/style、事件属性与
 * javascript: URI；srcset 等危险属性同样被剥掉。
 *
 * URI 白名单比 DOMPurify 默认更紧: 默认仍放行 data: URI (单测实证),
 * 这里只放行 http(s)/mailto/tel 与站内相对路径 (/、#、? 开头) ——
 * 与旧正则方案"图片仅 http(s)"的约束等价或更严。
 */
export function sanitizeRichHtml(html: string): string {
  return DOMPurify.sanitize(html, {
    ALLOWED_URI_REGEXP: /^(?:(?:https?|mailto|tel):|[/#?])/i,
  })
}
