# 11 个 active source 列表页候选清单（旭哥拍板）

**诊断基础**：domain_id=1 (PropTech) 当前 12 个 active source 中 11 个 URL 是单文章，永远 0 新增。
**目标**：把单文章 URL 换成真列表/栏目/blog 根，让 fetch 任务能持续发现新文。
**验证方式**：HTTP 200 + 页面内有 ≥3 个分页/子文章链接。

## ✅ 8 个简单替换（HTTP 验证通过，列表页明确）

| id | name | 当前 URL (单文章) | 候选列表 URL | 验证证据 |
|---|---|---|---|---|
| 60 | 解决方案-智慧建筑 | mohurd.gov.cn/.../art_1ad8ff... | `https://www.mohurd.gov.cn/xinwen/dfxx/` | 200 OK, 6KB (政府站列表，art_xxx 子文章) |
| 102 | 智能建筑与智慧城市 (深大BIM) | bim.szu.edu.cn/yjly/cszhjsygl.htm | `https://bim.szu.edu.cn/xwdt.htm` | 200 OK, 17KB, 含 info/1061/1742.htm 等 8 篇 + 分页 xwdt/1.htm, xwdt/10.htm |
| 126 | 绿联数字案例 | ugreen.cn/digitalDetail/312 | `https://www.ugreen.cn/digitalList.html` | 200 OK, 25KB, 含 digitalDetail/1640-1649 等 10 篇 + 9 个 digitalList/ 分类 |
| 178 | 广联达新闻 | glodon.com/news/1342.html | `https://www.glodon.com/news/` | 200 OK, 23KB, 含 news/1588-1599.html 等 12 篇 |
| 181 | Introduction to BIM | bim.szu.edu.cn/yjly/jybimdzhjz.htm | `https://bim.szu.edu.cn/xwdt.htm` | 同 102 |
| 187 | 清华 CRE | cre.tsinghua.edu.cn/info/1034/1425.htm | `http://www.cre.tsinghua.edu.cn/zxdt.htm` | 200 OK, 17KB, 中心动态栏目页 |
| 188 | Proptech Espresso (PwC) | pwc.co.uk/.../scale.html | `https://www.proptechespresso.com/` | 200 OK, 64KB, 含 episodes/season/1-6 共 6 季 + 多 episode URL |
| 196 | 和智互联 | hezhihulian.com/jiejue/42.html | `https://www.hezhihulian.com/news2/` | 200 OK, 32KB, 含 news2/358.html, 359.html 等多篇 |

**这 8 个 source 直接 UPDATE `url` 字段 + discovery_metadata 备份旧 url + status='validating' 即可**。

## ⚠️ 3 个复杂情况（旭哥决策）

### id=49 Autodesk BIM 360 Archives
- 当前 URL：`https://apps.autodesk.com/bim360/zh-cn/detail/index?id=730039650390784`（单产品详情）
- 候选 URL：
  - A. `https://apps.autodesk.com/bim360/zh-CN/` —— 商店的 BIM 360 分类页（200 OK, 134KB，但 Next.js 渲染，curl 看不到文章列表 — 可能要被 SPA 解析）
  - B. 删除此 source（不强求 Autodesk）
  - C. 换为 `https://www.autodesk.com/solutions/aec` —— 但 autodesk.com 全部 403

### id=109 IoT 中科院 (中科智城)
- 当前 URL：`https://www.iot-cas.com/newsinfo/7539108.html`（单文章）
- 实际：HTML 是 SPA 空壳，内容由 wanwang.xin CDN 的 .js 动态加载
- 候选 URL：
  - A. 保留 URL，但按 link_diffusion 扩散（系统已成功抓过 1 篇，说明 Crawler 有 Playwright — 试试）
  - B. deactivate（接受失败）

### id=119 home-touch
- 当前 URL：`http://www.home-touch.cn/news/423.html`
- 实际：整站 /news/ 是空白备案页（9KB 没文章列表）
- 候选：
  - A. deactivate（接受失败）
  - B. 换为 `https://smarthome.qianjia.com/news/` —— 千家智能家居网（真正的智能家居行业门户，200 OK，覆盖范围更广）
  - C. 换为 `https://home.cnmo.com/news/` —— CNMO 智能家居频道（2026 行业新闻）

## 执行方案（拍板后）

**Step 1 — 备份 + UPDATE**：
```sql
UPDATE sources s
SET
  url = '<new_url>',
  status = 'validating',
  discovery_metadata = COALESCE(discovery_metadata, '{}'::jsonb) ||
    jsonb_build_object(
      'old_url', s.url,
      'url_replaced_at', NOW(),
      'url_replace_reason', 'single_article_url_replaced_with_list_page'
    )
WHERE s.id IN (60, 102, 126, 178, 181, 187, 188, 196)
  AND s.is_active = true;
```

**Step 2 — 复杂情况单独决策**：
- id=49, 109, 119 单独处理（每个 UPDATE/DELETE 单独写）

**Step 3 — 验证窗口**（24h 后回头看）：
- 后端 log 中 fetch_content_hourly 任务能否获取新 source 的 articles ≥1
- 新文章 `published_at` 非 NULL（date 解析要工作）
- 7 天内 domain 1 文章数 >10（之前是 2 篇）

## 风险

1. **替换后若 list page 是 SPA**，还需 source.discoverer 配 headless=True，否则 0 抓取
2. **proptechespresso.com 是 podcast 站**，文章是音频转写，跟"新文章"可能有时差
3. **bim.szu.edu.cn/xwdt.htm 是"实验室新闻"**，跟 PropTech 主题贴合但更新频率不高

