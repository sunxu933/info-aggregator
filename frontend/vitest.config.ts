import path from 'node:path'
import { defineConfig } from 'vitest/config'

// 前端单元测试 (2026-11-29): 覆盖 lib 下的纯逻辑与安全关键函数。
// DOM 依赖的用例 (sanitize 需要 window) 在用例文件里用
// `// @vitest-environment happy-dom` 单独声明环境。
export default defineConfig({
  test: {
    environment: 'node',
    include: ['tests/unit/**/*.test.ts'],
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, '.'),
    },
  },
})
