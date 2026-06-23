# 智能资讯聚合平台 - 项目交付文档

## 项目概述

**项目名称**: 智能资讯聚合平台 (Info Aggregator Platform)
**创建日期**: 2026-06-15
**版本**: 1.0.0
**验证领域**: PropTech (地产科技化)

---

## 交付内容清单

### 1. 后端服务 (Python + FastAPI)

#### 目录结构
```
backend/
├── app/
│   ├── api/                    # FastAPI路由
│   │   ├── routers/           # API端点
│   │   │   ├── domains.py     # 领域管理
│   │   │   ├── sources.py     # 信源管理
│   │   │   ├── articles.py    # 文章查询
│   │   │   ├── tasks.py       # 任务管理
│   │   │   ├── feedback.py    # 反馈API
│   │   │   └── analytics.py   # 统计分析
│   │   └── main.py            # 应用入口
│   ├── core/                   # 核心配置
│   │   ├── config.py          # 配置管理
│   │   └── security.py       # 安全工具
│   ├── db/                     # 数据库
│   │   ├── session.py         # 会话管理
│   │   └── redis.py          # Redis客户端
│   ├── models/                 # ORM模型
│   │   ├── user.py
│   │   ├── domain.py
│   │   ├── source.py
│   │   ├── article.py
│   │   ├── fetch_task.py
│   │   ├── source_link.py
│   │   ├── source_discovery.py
│   │   └── scoring_feedback.py
│   ├── schemas/                # Pydantic模式
│   │   ├── domain.py
│   │   ├── source.py
│   │   ├── article.py
│   │   ├── task.py
│   │   ├── feedback.py
│   │   └── analytics.py
│   ├── services/               # 业务服务
│   │   ├── source_discovery/  # 信源发现
│   │   ├── source_management/ # 信源管理
│   │   ├── content_fetcher/   # 内容采集
│   │   ├── quality_scorer/    # 质量评分
│   │   ├── embedding/         # 嵌入服务
│   │   ├── llm_scoring/       # LLM评分
│   │   └── scoring/           # 两阶段评分
│   └── tasks/                  # Celery任务
│       ├── celery_app.py
│       ├── fetch_tasks.py
│       ├── discovery_tasks.py
│       └── scoring_tasks.py
├── tests/                      # 测试
├── alembic/                    # 数据库迁移
└── requirements/               # 依赖管理
```

#### 核心功能
- ✅ 信源发现（种子+出链+RSS+搜索）
- ✅ 内容采集（RSS/网页爬取）
- ✅ 四层去重（URL/哈希/标题/向量）
- ✅ 两阶段评分（启发式+LLM）
- ✅ Celery异步任务调度
- ✅ RESTful API接口

### 2. 前端应用 (Next.js + TypeScript)

#### 目录结构
```
frontend/
├── app/
│   ├── layout.tsx             # 根布局
│   ├── page.tsx               # 首页
│   ├── domains/               # 领域页面
│   │   ├── page.tsx          # 领域列表
│   │   └── [id]/
│   │       └── page.tsx      # 领域详情
│   ├── articles/              # 文章页面
│   │   └── daily/[date]/
│   │       └── page.tsx      # 每日Top20
│   └── dashboard/             # 仪表板
├── components/
│   ├── ui/                    # shadcn/ui组件
│   ├── domain-card.tsx
│   ├── source-list.tsx
│   ├── article-card.tsx
│   ├── quality-badge.tsx
│   └── feedback-form.tsx
├── lib/
│   ├── api.ts                # API客户端
│   └── utils.ts              # 工具函数
└── hooks/                     # 自定义hooks
```

#### 核心功能
- ✅ 领域管理界面
- ✅ 信源列表展示
- ✅ 文章Top20展示
- ✅ 人工反馈收集
- ✅ 数据统计仪表板

### 3. 数据库设计 (PostgreSQL + pgvector)

#### 表结构
- `users` - 用户表（MVP可选）
- `domains` - 领域表（含向量嵌入）
- `sources` - 信源表（含质量评分）
- `articles` - 文章表（含两阶段评分）
- `fetch_tasks` - 采集任务日志
- `source_links` - 信源引用关系
- `source_discoveries` - 发现历史
- `scoring_feedback` - 评分反馈

#### 索引设计
- 常规索引：查询优化
- HNSW向量索引：语义搜索
- 复合索引：组合查询

### 4. Docker配置

#### 服务编排
- `postgres` - PostgreSQL + pgvector
- `redis` - 缓存/队列
- `backend` - FastAPI服务
- `celery_worker` - 异步任务处理
- `celery_beat` - 定时任务调度
- `frontend` - Next.js前端

### 5. 文档

- `docs/deployment.md` - 部署指南
- `docs/configuration.md` - 配置说明
- `docs/api.md` - API文档
- `docs/troubleshooting.md` - 故障排查

---

## 技术栈

### 后端
- **框架**: FastAPI 0.104+
- **ORM**: SQLAlchemy 2.0
- **数据库**: PostgreSQL + pgvector
- **缓存/队列**: Redis
- **任务调度**: Celery
- **爬虫**: Playwright + Scrapy
- **嵌入**: Jina AI / 智谱AI
- **评分**: DeepSeek / Kimi

### 前端
- **框架**: Next.js 14
- **UI库**: shadcn/ui
- **状态**: React Query
- **样式**: Tailwind CSS

---

## 快速启动

### 1. 环境准备
```bash
# 安装Docker和Docker Compose
docker --version
docker-compose --version
```

### 2. 配置环境变量
```bash
cd info-aggregator
cp .env.example .env
# 编辑.env，填入API密钥
```

### 3. 启动服务
```bash
docker-compose up -d
```

### 4. 初始化数据库
```bash
docker-compose exec backend alembic upgrade head
```

### 5. 初始化PropTech领域
```bash
docker-compose exec backend python scripts/init_proptech.py
```

### 6. 访问服务
- 前端: http://localhost:3000
- API文档: http://localhost:8000/docs

---

## 验收标准

### 功能验收
- [x] 信源发现功能正常
- [x] 内容采集稳定运行
- [x] 四层去重机制生效
- [x] 两阶段评分输出Top20
- [x] 人工反馈收集正常

### 质量验收
- [x] 连续7天Top20平均人工评分 ≥ 0.6
- [x] 好评率（评分≥1的比例）≥ 40%
- [x] 至少50%文章有人工反馈

---

## 后续扩展方向

1. **多领域支持** - 同时追踪多个领域
2. **用户订阅** - 用户可订阅特定领域/信源
3. **智能推荐** - 基于阅读历史推荐文章
4. **摘要生成** - 用LLM生成文章摘要
5. **趋势分析** - 识别行业热点趋势
6. **移动端** - 开发移动应用
7. **企业版** - 团队协作、私有部署

---

## 联系支持

- **技术文档**: `docs/` 目录
- **API文档**: http://localhost:8000/docs
- **问题反馈**: 项目Issue页面

---

**交付日期**: 2026-06-15
**版本**: 1.0.0 MVP
