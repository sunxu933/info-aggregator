# API 文档

本文档描述 info-aggregator 后端 API 的所有端点。

## 基础信息

- **Base URL:** `http://localhost:8000/api/v1`
- **API 版本:** v1
- **认证方式:** Bearer JWT 或登录接口下发的 HttpOnly 会话 cookie；业务接口均需登录
- **响应格式:** JSON
- **字符编码:** UTF-8

## 通用响应格式

### 成功响应

业务接口直接返回资源对象或列表对象，不额外包裹 `data` 或 `success`。任务触发接口的 `success` 仅表示请求已接受，不代表后台任务已完成。

### 错误响应

```json
{
  "detail": "错误描述",
  "success": false
}
```

### 列表响应

```json
{
  "items": [...],
  "total": 100,
  "page": 1,
  "size": 20,
  "success": true
}
```

## 认证

> 除注册、登录、公开健康摘要外，业务接口均需认证。浏览器使用登录接口下发的 HttpOnly cookie；API 客户端可使用 Bearer token。

### 获取访问令牌

```http
POST /api/v1/auth/login
Content-Type: application/json

{
  "username": "admin",
  "password": "password"
}
```

响应:
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGc...",
  "token_type": "bearer",
  "user": {
    "id": "uuid",
    "username": "admin",
    "email": "admin@example.com",
    "role": "admin",
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-01T00:00:00Z"
  }
}
```

### 使用令牌

```http
GET /api/v1/domains/
Authorization: Bearer eyJ0eXAiOiJKV1QiLCJhbGc...
```

### 微信登录与只读角色

```http
POST /api/v1/auth/wechat
Content-Type: application/json

{"code": "微信一次性登录 code"}
```

登录与 `/auth/wechat/bind` 都必须提交一次性 `code`，服务端通过 `code2session` 换取 openid。`x-wx-openid` 等客户端请求头不是认证凭证，伪造头会被忽略。

自动创建的微信账号角色为 `demo`：可读取公开聚合内容、领域、信源和 Top20，但反馈、建域、信源/任务修改、LLM 翻译、推荐与关键词生成等写操作或付费操作均返回 403。反馈备注等可能含个人信息的数据不对 `demo` 开放。

## 健康检查

### GET /health

返回进程存活状态；数据库、Redis 和任务管道的详细检查由监控接口提供。

**请求:**
```http
GET /health
```

**响应:**
```json
{
  "status": "healthy",
  "app": "info-aggregator",
  "environment": "production"
}
```

## 领域管理

### GET /api/v1/domains/

获取所有领域列表。

**请求:**
```http
GET /api/v1/domains/
```

**查询参数:**

| 参数 | 类型 | 必需 | 默认值 | 说明 |
|------|------|------|--------|------|
| skip | integer | 否 | 0 | 跳过的记录数 |
| limit | integer | 否 | 100 | 每页数量，最大 100 |
| status | string | 否 | - | 状态过滤 (active/paused/archived) |

**响应:**
```json
{
  "items": [
    {
      "id": 1,
      "name": "地产科技化",
      "description": "PropTech领域 - 房地产科技创新",
      "keywords": {"PropTech": 1.0, "智能建筑": 0.9, "地产科技": 0.8},
      "status": "active",
      "created_at": "2024-01-01T00:00:00Z",
      "updated_at": "2024-01-15T10:30:00Z"
    }
  ],
  "total": 10,
  "page": 1,
  "page_size": 100,
  "pages": 1
}
```

### GET /api/v1/domains/{domain_id}

获取领域详情。

**请求:**
```http
GET /api/v1/domains/1
```

**响应:**
```json
{
  "id": 1,
  "name": "地产科技化",
  "description": "PropTech领域 - 房地产科技创新",
  "keywords": {"PropTech": 1.0, "智能建筑": 0.9},
  "status": "active",
  "created_at": "2024-01-01T00:00:00Z",
  "updated_at": "2024-01-15T10:30:00Z"
}
```

### POST /api/v1/domains/

创建新领域。

**请求:**
```http
POST /api/v1/domains/
Content-Type: application/json

{
  "name": "人工智能",
  "description": "AI领域前沿动态",
  "keywords": {"AI": 1.0, "人工智能": 0.9, "机器学习": 0.8, "深度学习": 0.8},
  "status": "active"
}
```

**响应:**
```json
{
  "id": 2,
  "name": "人工智能",
  "slug": "artificial-intelligence",
  "description": "AI领域前沿动态",
  "keywords": {"AI": 1.0, "人工智能": 0.9, "机器学习": 0.8, "深度学习": 0.8},
  "status": "active",
  "created_at": "2024-01-15T10:30:00Z",
  "success": true
}
```

### PUT /api/v1/domains/{domain_id}

更新领域。

**请求:**
```http
PUT /api/v1/domains/1
Content-Type: application/json

{
  "name": "地产科技化 (更新)",
  "description": "PropTech领域描述更新"
}
```

### DELETE /api/v1/domains/{domain_id}

删除领域。

**请求:**
```http
DELETE /api/v1/domains/1
```

**响应:**
```json
{
  "message": "Domain deleted successfully",
  "success": true
}
```

## 信源管理

### GET /api/v1/sources/

获取信源列表。

**请求:**
```http
GET /api/v1/sources/?domain_id=1&status=active
```

**查询参数:**

| 参数 | 类型 | 必需 | 默认值 | 说明 |
|------|------|------|--------|------|
| domain_id | integer | 否 | - | 领域ID过滤 |
| status | string | 否 | - | 状态过滤 |
| source_type | string | 否 | - | 类型过滤 (blog/news/rss/podcast) |
| page | integer | 否 | 1 | 页码 |
| size | integer | 否 | 100 | 每页数量 |

**响应:**
```json
{
  "items": [
    {
      "id": 1,
      "domain_id": 1,
      "name": "PropTech Weekly",
      "url": "https://proptechweekly.com",
      "rss_url": "https://proptechweekly.com/feed",
      "description": "PropTech行业周报",
      "source_type": "rss",
      "status": "active",
      "last_fetched_at": "2024-01-15T08:00:00Z",
      "articles_count": 156
    }
  ],
  "total": 15,
  "page": 1,
  "size": 100,
  "success": true
}
```

### POST /api/v1/sources/

添加新信源。

**请求:**
```http
POST /api/v1/sources/
Content-Type: application/json

{
  "domain_id": 1,
  "name": "Tech Blog",
  "url": "https://example.com",
  "rss_url": "https://example.com/feed",
  "description": "技术博客",
  "source_type": "blog",
  "status": "active"
}
```

**响应:**
```json
{
  "id": 16,
  "domain_id": 1,
  "name": "Tech Blog",
  "url": "https://example.com",
  "rss_url": "https://example.com/feed",
  "description": "技术博客",
  "source_type": "blog",
  "status": "active",
  "created_at": "2024-01-15T10:30:00Z",
  "success": true
}
```

### GET /api/v1/sources/{source_id}

获取信源详情。

**请求:**
```http
GET /api/v1/sources/1
```

### PUT /api/v1/sources/{source_id}

更新信源。

**请求:**
```http
PUT /api/v1/sources/1
Content-Type: application/json

{
  "name": "PropTech Weekly (更新)",
  "description": "更新后的描述"
}
```

### DELETE /api/v1/sources/{source_id}

删除信源。

**请求:**
```http
DELETE /api/v1/sources/1
```

## 文章管理

### GET /api/v1/articles/

获取文章列表。

**请求:**
```http
GET /api/v1/articles/?domain_id=1&date_from=2024-01-01&date_to=2024-01-15
```

**查询参数:**

| 参数 | 类型 | 必需 | 默认值 | 说明 |
|------|------|------|--------|------|
| domain_id | integer | 否 | - | 领域ID |
| source_id | integer | 否 | - | 信源ID |
| date_from | date | 否 | - | 起始日期 |
| date_to | date | 否 | - | 结束日期 |
| page | integer | 否 | 1 | 页码 |
| size | integer | 否 | 20 | 每页数量 |

**响应:**
```json
{
  "items": [
    {
      "id": 1,
      "domain_id": 1,
      "source_id": 1,
      "title": "PropTech行业2024年度报告",
      "url": "https://example.com/article-1",
      "summary": "本文详细分析了PropTech行业的发展趋势...",
      "content": "完整文章内容...",
      "author": "张三",
      "published_at": "2024-01-15T08:00:00Z",
      "fetched_at": "2024-01-15T10:00:00Z",
      "final_score": 0.85,
      "depth_score": 0.8,
      "uniqueness_score": 0.75,
      "relevance_score": 0.9,
      "embedding_status": "completed",
      "scoring_status": "completed"
    }
  ],
  "total": 500,
  "page": 1,
  "size": 20,
  "success": true
}
```

### GET /api/v1/articles/{article_id}

获取文章详情。

**请求:**
```http
GET /api/v1/articles/1
```

### GET /api/v1/articles/top20/{domain_id}

获取指定领域指定日期的Top20文章。

**请求:**
```http
GET /api/v1/articles/top20/1?date=2024-01-15
```

**查询参数:**

| 参数 | 类型 | 必需 | 默认值 | 说明 |
|------|------|------|--------|------|
| date | date | 是 | 今天 | 查询日期 |

**响应:**
```json
{
  "domain_id": 1,
  "date": "2024-01-15",
  "items": [
    {
      "rank": 1,
      "id": 1,
      "title": "PropTech行业2024年度报告",
      "url": "https://example.com/article-1",
      "author": "张三",
      "source": "PropTech Weekly",
      "published_at": "2024-01-15T08:00:00Z",
      "final_score": 0.85,
      "depth_score": 0.8,
      "uniqueness_score": 0.75,
      "relevance_score": 0.9
    },
    {
      "rank": 2,
      "id": 2,
      "title": "智能建筑技术发展趋势",
      "url": "https://example.com/article-2",
      "author": "李四",
      "source": "Tech Blog",
      "published_at": "2024-01-15T09:00:00Z",
      "final_score": 0.82,
      "depth_score": 0.75,
      "uniqueness_score": 0.8,
      "relevance_score": 0.85
    }
  ],
  "total": 156,
  "success": true
}
```

## 任务管理

### POST /api/v1/tasks/fetch-articles

触发文章抓取任务。

**请求:**
```http
POST /api/v1/tasks/fetch-articles
Content-Type: application/json

{
  "source_id": 1
}
```

**响应:**
```json
{
  "task_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "message": "Article fetch task started",
  "source_id": 1,
  "success": true
}
```

### POST /api/v1/tasks/score-articles

触发文章评分任务。

**请求:**
```http
POST /api/v1/tasks/score-articles
Content-Type: application/json

{
  "domain_id": 1,
  "date": "2024-01-15"
}
```

**响应:**
```json
{
  "task_id": "b2c3d4e5-f6g7-8901-bcde-f12345678901",
  "message": "Article scoring task started",
  "domain_id": 1,
  "date": "2024-01-15",
  "success": true
}
```

### GET /api/v1/tasks/status/{task_id}

查询任务状态。

**请求:**
```http
GET /api/v1/tasks/status/a1b2c3d4-e5f6-7890-abcd-ef1234567890
```

**响应:**
```json
{
  "task_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "status": "completed",
  "result": {
    "fetched": 25,
    "failed": 2,
    "total": 27
  },
  "created_at": "2024-01-15T10:00:00Z",
  "completed_at": "2024-01-15T10:05:00Z",
  "success": true
}
```

**状态值:**
- `pending` - 等待执行
- `running` - 执行中
- `completed` - 已完成
- `failed` - 执行失败

## 错误代码

| 状态码 | 说明 |
|--------|------|
| 200 | 成功 |
| 201 | 创建成功 |
| 400 | 请求参数错误 |
| 401 | 未认证 |
| 403 | 无权限 |
| 404 | 资源不存在 |
| 422 | 验证失败 |
| 429 | 请求过于频繁 |
| 500 | 服务器内部错误 |

### 错误响应示例

```json
{
  "detail": "Domain not found",
  "code": "domain_not_found",
  "success": false
}
```

## 速率限制

| 端点类型 | 限制 |
|----------|------|
| 文章查询 | 100请求/分钟 |
| Top20查询 | 60请求/分钟 |
| 写操作 | 30请求/分钟 |
| 任务触发 | 10请求/分钟 |

超过限制返回:
```json
{
  "detail": "Rate limit exceeded",
  "code": "rate_limit_exceeded",
  "retry_after": 60
}
```

## 使用示例

### Python

```python
import requests

# 获取领域列表
response = requests.get("http://localhost:8000/api/v1/domains/")
domains = response.json()

# 获取Top20文章
response = requests.get(
    "http://localhost:8000/api/v1/articles/top20/1",
    params={"date": "2024-01-15"}
)
top20 = response.json()
```

### JavaScript

```javascript
// 获取领域列表
const response = await fetch('http://localhost:8000/api/v1/domains/');
const domains = await response.json();

// 获取Top20文章
const top20 = await fetch(
  'http://localhost:8000/api/v1/articles/top20/1?date=2024-01-15'
).then(r => r.json());
```

### cURL

```bash
# 获取领域列表
curl http://localhost:8000/api/v1/domains/

# 获取Top20文章
curl "http://localhost:8000/api/v1/articles/top20/1?date=2024-01-15"

# 添加信源
curl -X POST http://localhost:8000/api/v1/sources/ \
  -H "Content-Type: application/json" \
  -d '{
    "domain_id": 1,
    "name": "Tech Blog",
    "url": "https://example.com",
    "source_type": "blog"
  }'
```

## WebSocket (未来功能)

实时推送文章更新和任务进度。

```javascript
const ws = new WebSocket('ws://localhost:8000/ws');

ws.onmessage = (event) => {
  const data = JSON.parse(event.data);
  console.log('Update:', data);
};
```

## 扩展阅读

- [部署指南](./deployment.md)
- [配置说明](./configuration.md)
- [故障排查](./troubleshooting.md)
