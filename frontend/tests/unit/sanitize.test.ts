// @vitest-environment jsdom
// DOMPurify 需要兼容良好的真实 DOM 解析 (happy-dom 的序列化与它不兼容,
// 会把 <p> 剥掉而保留 <script>), 故单独声明 jsdom 环境
import { describe, expect, it } from 'vitest'
import { sanitizeRichHtml } from '@/lib/sanitize'

describe('sanitizeRichHtml (DOMPurify)', () => {
  it('剥掉 script 与常规事件属性', () => {
    const out = sanitizeRichHtml(
      '<p>ok</p><script>alert(1)</script><img src="http://127.0.0.1/a.png" onerror="x">'
    )
    expect(out).toContain('<p>ok</p>')
    expect(out).not.toContain('<script')
    expect(out).not.toContain('onerror')
  })

  it('斜杠分隔的 /onerror 与实体编码的 javascript: 被清除 (旧正则方案漏过的两类)', () => {
    const out = sanitizeRichHtml(
      '<img src="http://127.0.0.1/a.png" /onerror="x"><a href="&#106;avascript:go()">t</a>'
    )
    expect(out).not.toContain('onerror')
    expect(out).not.toContain('avascript:')
  })

  it('未加引号的 javascript: 与未闭合 iframe 被清除', () => {
    const out = sanitizeRichHtml('<a href=javascript:go()>t</a><iframe src="https://e.com/">')
    expect(out).not.toContain('javascript')
    expect(out).not.toContain('<iframe')
  })

  it('保留 http(s) 图片与链接, 链接强制新窗口', () => {
    const out = sanitizeRichHtml(
      '<a href="https://a.com/x">t</a><img src="https://a.com/i.png">'
    )
    expect(out).toContain('https://a.com/x')
    expect(out).toContain('target="_blank"')
    expect(out).toContain('rel="noopener noreferrer"')
    expect(out).toContain('https://a.com/i.png')
  })

  it('data: URI 被剥除', () => {
    const out = sanitizeRichHtml('<img src="data:text/html,x">')
    expect(out).not.toContain('data:text/html')
  })
})
