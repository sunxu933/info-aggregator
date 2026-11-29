import { test, expect, type Page } from '@playwright/test'
import { mockApi, seedAuth } from './helpers'

/**
 * F7 — 第三轮新功能 (2026-11-29):
 * 首页领域选择进地址栏 / 搜索命中词高亮 / 详情页反馈区 / 新政速览改造。
 */

const DOMAINS = {
  items: [
    { id: 1, name: '房产科技 PropTech' },
    { id: 2, name: 'AI企业应用' },
  ],
  total: 2,
}

const FEED_ITEMS = {
  total: 1,
  skip: 0,
  limit: 20,
  items: [
    {
      id: 601,
      title: 'AI 企业应用新趋势',
      url: 'https://example.com/601',
      excerpt: '企业级 AI 应用正从单点工具走向端到端流程自动化。',
      source_name: '量子位',
      domain_id: 2,
      domain_name: 'AI企业应用',
      published_at: '2026-08-06T08:30:00+08:00',
      final_rank_score: 0.92,
      final_rank_percentile: 95,
    },
  ],
}

const TOP20 = {
  domain_id: null,
  domain_name: 'All Domains',
  score_date: '2026-08-06',
  total_articles: 1,
  generated_at: '2026-08-06T09:00:00+08:00',
  items: [],
}

const TRENDING = {
  hours: 24,
  cutoff_time: '2026-08-05T09:00:00+08:00',
  total_items: 0,
  items: [],
}

async function mockHome(page: Page) {
  await mockApi(page, [
    { method: 'GET', matcher: '/domains/', response: DOMAINS },
    { method: 'GET', matcher: '/content/items', response: FEED_ITEMS },
    { method: 'GET', matcher: '/articles/top20', response: TOP20 },
    { method: 'GET', matcher: '/content/trending', response: TRENDING },
  ])
}

test.describe('F7 — 首页领域选择进地址栏', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockHome(page)
  })

  test('点击领域 chip 后 URL 带 ?domain=，刷新后保持', async ({ page }) => {
    await page.goto('/')
    await expect(page.getByText('AI 企业应用新趋势').first()).toBeVisible()
    await page.getByRole('button', { name: 'AI企业应用' }).click()
    await expect(page).toHaveURL(/domain=2/)
    // 刷新: 领域从地址栏恢复, 内容流不回落到"全部领域"
    await page.reload()
    await expect(page).toHaveURL(/domain=2/)
    await expect(page.getByText('AI 企业应用新趋势').first()).toBeVisible()
  })

  test('"全部领域"视图下卡片显示领域标签', async ({ page }) => {
    await page.goto('/')
    await expect(
      page.locator('a[href="/domains/2"]').first()
    ).toBeVisible()
  })
})

const SEARCH_RESULTS = {
  total: 1,
  skip: 0,
  limit: 20,
  items: [
    {
      id: 602,
      title: '大模型推理成本下降的新路径',
      url: 'https://example.com/602',
      excerpt: '推理成本下降靠量化与蒸馏。',
      source_name: 'AWS Blog',
      published_at: '2026-08-04T08:00:00+08:00',
      final_rank_score: 0.82,
    },
  ],
}

test.describe('F7 — 搜索命中词高亮', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockApi(page, [
      { method: 'GET', matcher: '/domains/', response: DOMAINS },
      { method: 'GET', matcher: '/content/search', response: SEARCH_RESULTS },
    ])
  })

  test('标题与摘要中的关键词带 mark 高亮', async ({ page }) => {
    await page.goto('/search?q=推理')
    await expect(page.getByText('找到 1 条结果')).toBeVisible()
    const marks = page.locator('main mark')
    await expect(marks.first()).toHaveText('推理')
    // 标题与摘要各至少一处 (同一词命中两次)
    expect(await marks.count()).toBeGreaterThanOrEqual(2)
  })

  test('无关键词直接访问不高亮', async ({ page }) => {
    await page.goto('/search')
    await expect(page.getByText('输入至少 2 个字符开始搜索')).toBeVisible()
    await expect(page.locator('main mark')).toHaveCount(0)
  })
})

const DETAIL = {
  id: 603,
  title: '济南优化调整住房公积金政策',
  url: 'https://example.com/603',
  content: '<p>11月24日，济南住房公积金中心进一步调整住房公积金政策。</p>',
  content_zh: null,
  excerpt: null,
  language: 'zh',
  source: { id: 1, name: '住房城乡建设部', url: 'https://example.com' },
  domain: { id: 2, name: '房地产政策' },
  published_at: '2026-08-05T10:00:00+08:00',
  published_at_estimated: false,
  final_rank_score: 0.62,
  final_rank_percentile: 85,
  is_top20: false,
  word_count: 120,
}

test.describe('F7 — 详情页反馈区', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockApi(page, [
      { method: 'GET', matcher: '/content/items/603', response: DETAIL },
      {
        method: 'POST',
        matcher: '/feedback/',
        response: {
          id: 1,
          article_id: 603,
          relevance_score: 5,
          quality_score: 5,
          hidden_from_top20: false,
        },
      },
    ])
  })

  test('反馈区默认折叠, 展开后提交出成功提示', async ({ page }) => {
    await page.goto('/articles/603')
    await expect(page.getByRole('heading', { name: '济南优化调整住房公积金政策' })).toBeVisible()
    // 中文正文不渲染翻译切换按钮 (只保留"阅读原文"外链)
    await expect(page.getByRole('button', { name: '翻译成中文' })).toHaveCount(0)

    const feedbackButton = page.getByRole('button', { name: '写反馈' })
    await expect(feedbackButton).toBeVisible()
    await feedbackButton.click()
    // 展开后出现相关性快捷键"好" (可达名是 aria-label"好评", 与质量键区分)
    await page.getByRole('button', { name: '好评' }).click()
    await expect(page.getByText('反馈已提交')).toBeVisible()
  })
})

const POLICY_DOC = {
  total: 1,
  pages: 1,
  page: 1,
  items: [
    {
      id: 501,
      title: '济南市住房公积金管理委员会关于调整住房公积金提取政策的通知',
      url: 'https://example.com/policy/501',
      doc_type: '通知',
      doc_region: '山东',
      doc_number: '济公积金委〔2026〕3 号',
      doc_issuing_authority: '济南住房公积金中心',
      doc_effective_date: '2026-09-01',
      published_at: '2026-08-05T10:00:00+08:00',
      published_at_estimated: false,
      source_name: '济南住房公积金中心',
      final_score: 0.454,
    },
  ],
}

test.describe('F7 — 新政速览', () => {
  test.beforeEach(async ({ page }) => {
    await seedAuth(page)
    await mockApi(page, [
      {
        method: 'GET',
        matcher: '/policy/facets',
        response: { regions: ['山东'], doc_types: ['通知'], authorities: ['济南住房公积金中心'] },
      },
      { method: 'GET', matcher: '/policy/documents', response: POLICY_DOC },
    ])
  })

  test('条目主链接进站内详情, 不向读者展示得分', async ({ page }) => {
    await page.goto('/policies')
    const internal = page.locator('main a[href="/articles/501"]')
    await expect(internal).toBeVisible()
    await expect(internal).toContainText('济南市住房公积金管理委员会')
    // 原网站降级为辅助"原文链接"
    await expect(page.getByRole('link', { name: '原文链接' })).toBeVisible()
    // 读者界面不再出现"得分 0.454"
    await expect(page.getByText(/得分 0\.\d/)).toHaveCount(0)
    await expect(page.getByRole('button', { name: '导出 CSV' })).toBeVisible()
  })

  test('筛选条件写进地址栏', async ({ page }) => {
    await page.goto('/policies')
    // 四个下拉依次是 地区 / 文种 / 机关 / 时间 (radix select)
    await page.getByRole('combobox').nth(3).click()
    await page.getByRole('option', { name: '最近 7 天' }).click()
    await expect(page).toHaveURL(/range=7/)
    // 支持分享: 直接带参打开, 下拉保持选中
    await page.goto('/policies?range=7')
    await expect(page.locator('main')).toContainText('最近 7 天')
  })
})
