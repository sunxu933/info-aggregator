import path from 'node:path'
import { defineConfig } from 'vitest/config'

// 前端单元测试 (2026-11-29): 覆盖 lib 下的纯逻辑与安全关键函数。
// DOM 依赖的用例 (sanitize 需要 window) 在用例文件里用
// `// @vitest-environment happy-dom` 单独声明环境。
export default defineConfig({
  test: {
    environment: 'node',
    include: ['tests/unit/**/*.test.ts'],
    // CI (Node 20) 的 forks 池起 jsdom 环境报 "Cannot read properties of
    // undefined (reading 'bind')" —— threads 池无此问题
    pool: 'threads',
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, '.'),
    },
  },
})
