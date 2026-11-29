import { describe, expect, it } from 'vitest'
import { parseApiDate } from '@/lib/time'

describe('parseApiDate', () => {
  it('纯日期按 UTC 零点解析 (东八区凌晨不位移)', () => {
    expect(parseApiDate('2026-11-28').toISOString()).toBe('2026-11-28T00:00:00.000Z')
  })

  it('带 Z 的完整时间原样解析', () => {
    const d = parseApiDate('2026-11-28T08:05:20.373896Z')
    expect(d.toISOString()).toContain('2026-11-28T08:05:20.373')
  })

  it('带时区偏移的解析为对应 UTC 时刻', () => {
    expect(parseApiDate('2026-11-28T20:00:00+08:00').toISOString()).toBe(
      '2026-11-28T12:00:00.000Z'
    )
  })

  it('无时区的 ISO 串按 UTC 补 Z (后端存的是 naive UTC)', () => {
    expect(parseApiDate('2026-11-28T08:05:20').toISOString()).toBe(
      '2026-11-28T08:05:20.000Z'
    )
  })
})
