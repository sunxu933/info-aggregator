# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository Overview

本仓库是一个**中文 AI 信息聚合平台**的工作区,**不包含 OpenSearch 源码**。整个仓库围绕"智能资讯聚合平台"项目展开,**所有代码与文档都在 `info-aggregator/` 子目录**。

> 历史背景:仓库早期曾在根目录平铺 `app/`、`backend/`、`frontend/`、`models/`、`parsers/`、`stage1/`、`temp/` 等(v0 散落布局),已于 2026-07-04 整体移除。两份顶层设计文档与 CLAUDE.md 已于 2026-07-16 移入 `info-aggregator/`(设计文档在 `docs/` 下)。
>
> 注:旧版 CLAUDE.md 中关于 "OpenSearch (Java/Gradle)" 的描述**与实际不符** —— 本仓库不存在 `build.gradle`、`gradlew`、Java 源码或 OpenSearch 任何子目录(如 `libs/`、`server/`、`distribution/`)。

---

## 文档入口(docs/)

| 文件 | 用途 |
|------|------|
| `信息聚合平台设计方案.md` | 项目设计文档,含需求、技术选型、数据库设计、API 规范(验证领域:PropTech 地产科技化) |
| `信息聚合平台验证报告.md` | 多代理验证报告(2026-06-16 总体 80% 通过);P0 问题已在 Sprint 4-5 全部修复,详见 `.workbuddy/todos/p0-tracker.md` |

修改任何业务逻辑前**先读 `.workbuddy/todos/p0-tracker.md`** (旭哥 P0 进度跟踪),再读顶层两个设计文档。
2026-06-16 验证报告里的 P0 问题(`seed_strategy.py` 字段错位、`authority_evaluator.py` 假实现等)**已全部修复**(详见 `p0-tracker.md` Sprint 5 commit 部分)。

---

## 主项目:`info-aggregator/`

**所有新功能开发、Bug 修复应在此目录进行**。

### 项目结构

```
info-aggregator/
├── backend/                  # Python FastAPI 后端
│   ├── app/
│   │   ├── api/              # FastAPI 路由(routers/, main.py)
│   │   ├── core/             # 配置(config.py)、认证(auth.py)、安全(security.py)
│   │   ├── db/               # 数据库会话
│   │   ├── models/           # SQLAlchemy 2.0 ORM 模型
│   │   ├── schemas/          # Pydantic schema
│   │   ├── services/         # 业务服务
│   │   │   ├── source_discovery/   # 信源发现(种子+出链扩散+RSS目录+搜索)
│   │   │   ├── content_fetcher/    # 内容采集(RSS/网页,四层去重)
│   │   │   ├── quality_scorer/     # 两阶段评分(启发式+LLM)
│   │   │   ├── llm_scoring/        # LLM 评分实现
│   │   │   ├── embedding/          # Jina 向量化
│   │   │   ├── scoring/            # 评分通用逻辑
│   │   │   └── source_management/  # 信源 CRUD
│   │   ├── tasks/            # Celery 异步任务
│   │   │   ├── celery_app.py
│   │   │   ├── discovery_tasks.py
│   │   │   ├── fetch_tasks.py
│   │   │   ├── scoring_tasks.py
│   │   │   └── embedding_tasks.py
│   │   └── main.py           # 应用入口
│   ├── alembic/              # 数据库迁移
│   ├── tests/                # pytest 测试
│   ├── requirements/         # 依赖(requirements.txt + init.sql)
│   └── .env.example          # 环境变量模板
├── frontend/                 # Next.js 14 前端(App Router)
│   ├── app/                  # 路由页面(domains/, page.tsx)
│   ├── components/           # React 组件
│   ├── hooks/                # 自定义 hooks
│   ├── lib/                  # 工具函数
│   ├── tests/                # 前端测试(playwright 配置存在)
│   └── package.json
├── shared/                   # 前后端共享类型
├── docker/                   # docker-compose.yml、postgres 配置
├── docs/                     # 项目文档
│   └── archive/              # 过程性文档(交付/测试报告、早期种子数据快照)
├── scripts/                  # 正规工具脚本(init_proptech.py、deploy.sh 等)
│   └── archive/              # 一次性脚本归档(Phase 0/1 迁移执行、embedding 生成等)
├── logs/                     # 运行日志(自动生成,内容已 .gitignore)
├── Makefile                  # 顶层命令封装(主要面向 Docker)
└── README.md                 # 项目说明(中文)
```

### 技术栈

- **后端**: Python 3.11+ / FastAPI / SQLAlchemy 2.0(async)/ PostgreSQL + pgvector / Redis / Alembic / Celery
- **前端**: Next.js 14 / TypeScript / Tailwind CSS / shadcn/ui
- **AI**: Jina Embedding(向量化)、DeepSeek/Kimi API(LLM 评分)
- **测试**: pytest(后端)、playwright(前端)

### 后端开发

```bash
cd info-aggregator/backend

# 虚拟环境
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# 安装依赖(注意: requirements/ 目录下,不是根 requirements.txt)
pip install -r requirements/requirements.txt

# 启动数据库(从项目根)
cd ..
docker-compose -f docker/docker-compose.yml up -d postgres redis

# 数据库迁移
cd backend
alembic upgrade head

# 启动开发服务器
uvicorn app.main:app --reload --port 8000
```

### 前端开发

```bash
cd info-aggregator/frontend
npm install
npm run dev          # 默认 http://localhost:3000
```

### 测试

```bash
# 后端
cd info-aggregator/backend
pytest
pytest --cov=app --cov-report=html    # 覆盖率

# 前端
cd info-aggregator/frontend
npm test
npm run test:coverage
```

### 代码质量

```bash
# 后端(在 info-aggregator/backend/ 下)
black app/ tests/
ruff check app/ tests/
mypy app/

# 前端(在 info-aggregator/frontend/ 下)
npm run lint
npm run format
```

### 数据库迁移

```bash
cd info-aggregator/backend
alembic revision --autogenerate -m "description"   # 生成迁移
alembic upgrade head                                # 应用
alembic downgrade -1                                # 回滚
```

### 一键启动(Windows 脚本)

```bash
# Windows
info-aggregator\start.bat          # 启动后端+Celery(worker+beat)+前端(4 进程)
info-aggregator\stop.bat           # 停止
info-aggregator\start-stable.bat   # 稳定版启动
info-aggregator\check-services.bat # 检查服务状态

# 也可用 Makefile(在 info-aggregator/ 下,主要面向 Docker)
make help
```

### 关键环境变量

参考 `info-aggregator/backend/.env.example`:

| 变量 | 用途 |
|------|------|
| `DATABASE_URL` | PostgreSQL 连接(含 pgvector) |
| `REDIS_URL` | Redis 连接 |
| `CELERY_BROKER_URL` | Celery broker |
| `LLM_API_KEY` | LLM(DeepSeek/Kimi)评分密钥 |
| `JINA_API_KEY` | Jina Embedding 密钥 |
| `SECRET_KEY` | JWT 签名密钥 |

---

## 业务核心要点(来自设计文档)

1. **信源发现四策略**:种子 / 出链扩散 / RSS 目录 / 搜索补充 → `source_discovery/` 服务
2. **采集四层去重**:精确 URL / 标题指纹 / 内容哈希 / 向量相似度 → `content_fetcher/`
3. **两阶段评分**:廉价启发式筛选(相关性+时效性)→ LLM 深度分析(深度+独特性)→ 输出每日 Top 20
4. **验证领域**:PropTech(地产科技化),通过 `scripts/init_proptech.py` 初始化种子数据
5. **当前状态(2026-07-14,断档 10 天后实盘回归)**:
   - ✅ P0 #1-#11 + 自加 4 项 (Celery eager / N+1 / 状态机 / 空安全) **全部 done**
   - ✅ 状态机 bug 修复 + 6 回归测试
   - ✅ Phase 0 hostname 黑名单 (软删 160 source, PropTech active 172→12)
   - ✅ Phase 1 AuthorityEvaluator 填字段 (12 保留 source)
   - ✅ Phase 2 Baidu HTML scraping 替代 Google CSE (search_supplement.py +508 行)
   - ✅ Sprint 5 commit `79bf721` 落地 (87 files / +8066 / -1134 行), **已 push**
   - ✅ Frontend API timeout 30s → 90s, Docker supervisor 自动拉起 info-postgres/info-redis
   - ✅ **目录结构优化 (2026-07-04)**:v0 散落布局整体移除,运行产物清理,过程性文档与一次性脚本归档(`docs/archive/`、`scripts/archive/`),`info-aggregator/` 顶层 35→13 项;移除项备份在 `F:\学习\opensearch_cleanup_backup_20260704\`(项目外,可恢复)
   - ✅ **3 个增量 commit 已 push (7-06~7-07)**:`3ea8e0e` (feedback 隐藏)、`3570359` (目录优化+启动器)、`d8f449b` (称呼清理)
   - ✅ **新增 feedback 隐藏功能 (`hidden_by_feedback`)**:Article 字段 + alembic 迁移 `a3b4c5d6e7f8` + Top20 双处过滤 + 3 ghost button FeedbackForm
   - ✅ **新增启动器 (`scripts/launch_*.py` + `start_all.py` / `stop_all.py`)**:5 个无窗口 Python 启动器 + 一键启停 + celery_beat_patch 模块化
   - ✅ **新增 `docs/superpowers/` 设计系统**:`specs/2026-07-06-feedback-redesign-design.md` + `plans/2026-07-06-feedback-redesign.md`
   - ✅ **断档恢复 (7-14)**:docker_supervisor.py 因 ⚠ emoji 触发 GBK `UnicodeEncodeError` 7-04 17:52 崩溃 → 10 天无人重启 → 修复(`90bd7f1` `try/except UnicodeEncodeError` 兜底 `print()`) → 重启 4 应用栈 + supervisor detached (PID 13268)
   - ⏳ **待 push**: `90bd7f1` (环境代理 7892 不可达,需手动 push)
   - ⏳ P1/P2 backlog: ADR / PR review / Runbook / 171 router 直连 / Source 56 字段 / SIGTERM 根因 / fetch endpoint 重构 / **外置 watchdog 防 supervisor 二次静默**

---

## 工作约定

- **绝对路径工作**:本仓库处于 WSL2 `/mnt/f/学习/opensearch/`,会话语境中请使用绝对路径
- **跨 Windows/WSL 路径**:源码在 Windows (`F:\学习\opensearch\`),Shell 在 WSL2 (`/mnt/f/学习/opensearch/`),Python 启动脚本中常见两者混用
- **运行命令目录**:所有 `cd` 都在同一条 Bash 命令内完成(`Bash` 工具的 CWD 在命令结束后会被环境重置回 `/root`)
- **不要执行**:`./gradlew`、`./gradlew test` 等 OpenSearch Gradle 命令 —— 此项目无 Java/Gradle 构建
- **历史备份**:2026-07-04 目录优化前的 v0 全套与冗余脚本备份在 `F:\学习\opensearch_cleanup_backup_20260704\`(项目外,可随时恢复)
