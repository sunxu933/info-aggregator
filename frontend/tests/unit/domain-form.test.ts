import { describe, expect, it } from 'vitest'
import {
  createInitialValues,
  formatKeywordsForInput,
  parseKeywordsInput,
} from '@/lib/domain-form'

describe('parseKeywordsInput', () => {
  it('半角逗号与冒号', () => {
    expect(parseKeywordsInput('AI:0.9, BIM')).toEqual({ AI: 0.9, BIM: 1.0 })
  })

  it('全角逗号与冒号同样支持', () => {
    expect(parseKeywordsInput('AI：0.9，BIM')).toEqual({ AI: 0.9, BIM: 1.0 })
  })

  it('非法权重整词丢弃; 全部非法返回 undefined', () => {
    expect(parseKeywordsInput('AI:abc')).toBeUndefined()
    expect(parseKeywordsInput('AI:0.8, BIM:oops')).toEqual({ AI: 0.8 })
  })

  it('空串返回 undefined (让后端走默认逻辑)', () => {
    expect(parseKeywordsInput('')).toBeUndefined()
    expect(parseKeywordsInput('   ')).toBeUndefined()
  })
})

describe('formatKeywordsForInput', () => {
  it('按权重降序输出', () => {
    expect(formatKeywordsForInput({ AI: 0.5, BIM: 0.9 })).toBe('BIM:0.9, AI:0.5')
  })

  it('空值与异常输入返回空串', () => {
    expect(formatKeywordsForInput(null)).toBe('')
    expect(formatKeywordsForInput(undefined)).toBe('')
    expect(formatKeywordsForInput('not-a-dict' as never)).toBe('')
  })
})

describe('createInitialValues', () => {
  it('缺省全空, status 默认 active', () => {
    expect(createInitialValues()).toEqual({
      name: '',
      description: '',
      keywordsInput: '',
      status: 'active',
    })
  })

  it('用给定值覆盖', () => {
    expect(
      createInitialValues({ name: 'X', keywordsInput: 'AI:0.9', status: 'paused' })
    ).toEqual({ name: 'X', description: '', keywordsInput: 'AI:0.9', status: 'paused' })
  })
})
