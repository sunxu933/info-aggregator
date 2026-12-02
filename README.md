# 智能资讯聚合平台

基于AI的智能资讯聚合与分析平台，自动发现信源、采集内容、筛选每日高质量文章。

## 功能特性

- 🔍 **智能信源发现**: 种子+出链扩散+RSS目录+搜索补充
- 📡 **内容采集**: 支持RSS/网页爬取，四层去重机制
- 🎯 **两阶段评分**: 廉价启发式筛选 + LLM深度分析
- 📊 **Top20筛选**: 每日输出最高质量的20篇文章
- 🔄 **反馈闭环**: 人工反馈 → 分数校准 → 模型误差统计

## 技术栈

### 后端
- **Python 3.11+** + **FastAPI** - 高性能异步Web框架
- **SQLAlchemy 2.0** - 现代化ORM，支持async/await
- **PostgreSQL** + **pgvector** - 向量存储、相关性评分与去重
- **Redis** - 缓存和任务队列
- **Alembic** - 数据库迁移管理

### 前端
- **Next.js 14** - React App Router，服务端渲染
- **TypeScript** - 端到端类型安全
- **Tailwind CSS** - 原子化样式
- **shadcn/ui** - 高质量React组件库

### AI服务
- **Jina Embedding** - 文本向量化
- **DeepSeek/Kimi API** - LLM深度评分

## 项目结构

```
info-aggregator/
├── backend/           # Python 后端服务
│   ├── app/          # 应用代码
│   │   ├── api/      # API 路由
│   │   ├── core/     # 核心配置
│   │   ├── models/   # 数据模型
│   │   ├── schemas/  # Pydantic schemas
│   │   ├── services/ # 业务逻辑
│   │   └── main.py   # 应用入口
│   ├── tests/        # 测试代码
│   ├── requirements/ # 依赖管理
│   └── alembic/      # 数据库迁移
├── frontend/         # Next.js 前端应用
│   ├── app/         # App Router 页面
│   ├── components/  # React 组件
│   ├── lib/         # 工具函数
│   ├── tests/       # Playwright e2e
│   └── public/      # 静态资源
├── miniprogram/       # 秒知零一 Taro 微信小程序
├── shared/          # 共享类型定义
│   └── types/       # TypeScript 类型
├── docker/          # Docker 配置
├── docs/            # 项目文档
├── scripts/         # 工具脚本
└── README.md        # 项目说明
```

## 快速开始

### 环境要求

- Node.js 20.9+
- Python 3.11+
- PostgreSQL 16(本项目当前运行在 `localhost:5433`)+ Redis

### 当前部署拓扑(Windows 原生四进程)

> 生产部署目前是 **Windows 原生进程**,不是 Docker:`backend`(uvicorn :8000)、
> `frontend`(next start :3000)、Celery `fetch` / `discovery` worker、celery-beat,
> 由 `scripts/launch_*.py` 启动、`scripts/watchdog.py` 常驻自愈。
> `docker/` 下的 compose 文件仅作参考(其 worker 未配置队列路由,与原生拓扑不一致)。

```bash
# 一键启动全栈
python scripts/start_all.py

# 健康检查
python scripts/runtime_health.py
```

### 本地开发

#### 后端

```bash
cd backend

# 创建虚拟环境
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 安装依赖
pip install -r requirements/requirements.txt

# 运行数据库迁移
alembic upgrade head

# 启动开发服务器
uvicorn app.main:app --reload --port 8000
```

#### 前端

```bash
cd frontend

# 安装依赖
npm install

# 启动开发服务器
npm run dev
```

## 功能特性

### 信源管理
- 支持 RSS/Atom 订阅源
- 支持 API 数据源
- 支持网页爬取
- 信源分类和标签管理

### 内容采集
- 定时自动采集
- 增量更新机制
- 并发处理优化
- 错误重试机制

### 智能处理
- AI 驱动的质量评分
- 内容去重和相似度检测
- 自动摘要生成
- 关键词提取

### 资讯展示
- 多维度筛选和排序
- 个性化推荐
- 阅读历史追踪
- 收藏和分享功能

## PropTech验证领域

PropTech(地产科技化)作为验证领域，包含:
- 智能建筑
- 物业管理数字化
- 地产数据分析
- CRE Tech
- 智慧园区

### 初始化PropTech领域

```bash
# 使用Docker Compose
docker-compose exec backend python scripts/init_proptech.py

# 本地开发环境
cd backend
python ../scripts/init_proptech.py
```

## 开发指南

### 代码风格

- 后端: 遵循 PEP 8 规范
- 前端: 使用 ESLint + Prettier

### 提交规范

遵循 [Conventional Commits](https://www.conventionalcommits.org/) 规范。

### 测试

```bash
# 后端测试
cd backend
pytest

# 前端类型、单元测试与 e2e
cd frontend
npm run typecheck
npm test
npm run test:e2e

# 小程序类型、单元测试与微信构建
cd miniprogram
npm run check
```

## 许可证

MIT License

## 联系方式

如有问题或建议，请提交 Issue。
