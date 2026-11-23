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
| `信息聚合平台验证报告.md` | 多代理验证报告(2026-06-16 初版,总体 80% 通过)。**该报告已严重过期**:它把 content/quality/admin 等路由标为 "0% 纯 TODO",而这些路由早已实现。读它只当历史记录,不要当现状。 |
| `CAPABILITY-MATRIX.md` | **能力矩阵 + 影子差分报告**(2026-10-28)。按「能力」而非「文件」组织,每条能力给机器可判定的见证方式;含胖版 vs 瘦版的 3×3 重复实验结论、决策表、需求挑战清单、分阶段迁移计划 S0–S7。**改动核心逻辑前先读它。** |

修改业务逻辑前先读 `docs/信息聚合平台设计方案.md`(需求与数据流),再读 `docs/api.md`(接口契约)。
2026-10-27 的全量代码审计结论与修复清单见本文件末尾「当前状态」一节。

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
│   │   │   ├── scoring/            # 评分通用逻辑(stage1/stage2/ranker/aggregator)
│   │   │   ├── llm_scoring/        # LLM 评分实现(3 个客户端 + 批量评分器 + 解析器)
│   │   │   ├── embedding/          # 向量化(jina/zhipu/minimax/dashscope/openai)
│   │   │   ├── monitoring/         # 监控检查与告警
│   │   │   └── source_management/  # 信源 CRUD 与质量评估器
│   │   ├── tasks/            # Celery 异步任务
│   │   │   ├── celery_app.py
│   │   │   ├── discovery_tasks.py
│   │   │   ├── fetch_tasks.py
│   │   │   ├── scoring_tasks.py
│   │   │   └── embedding_tasks.py
│   │   └── main.py           # 应用入口
│   ├── alembic/              # 数据库迁移(**schema 唯一真源**)
│   ├── ratelimit.env         # slowapi 专用 ASCII 配置(见下方「编码陷阱」)
│   ├── tests/                # pytest 测试
│   ├── requirements/         # 依赖(requirements.txt)
│   └── .env.example          # 环境变量模板
├── frontend/                 # Next.js 14 前端(App Router)
│   ├── app/                  # 路由页面(domains/, page.tsx)
│   ├── components/           # React 组件
│   ├── lib/                  # 工具函数(api.ts / auth-context.tsx)
│   ├── tests/e2e/            # Playwright 用例
│   └── package.json
├── shared/                   # 前后端共享类型(**当前为空**,类型定义散在 frontend/lib)
├── docker/                   # docker-compose.yml(数据层;应用进程跑在 Windows 原生)
├── docs/                     # 项目文档
│   └── archive/              # 过程性文档(交付/测试报告、早期种子数据快照)
├── scripts/                  # 正规工具脚本(start_all.py / stop_all.py / start_redis.py 等)
│   ├── shadow_diff/          # 影子差分工具(胖版 vs 瘦版 逐字段比对,见 docs/CAPABILITY-MATRIX.md)
│   └── archive/              # 一次性脚本归档(Phase 0/1 迁移执行、embedding 生成等)
├── logs/                     # 运行日志(自动生成,内容已 .gitignore)
├── start-all.bat / stop-all.bat / check-services.bat   # 一键启停与状态检查
└── README.md                 # 项目说明(中文)
```

> `frontend/hooks/`、`Makefile`、`backend/app/services/quality_scorer/` **不存在**,旧版 CLAUDE.md 里的这些条目已删除。

### 技术栈

- **后端**: Python 3.11+ / FastAPI / SQLAlchemy 2.0(async)/ PostgreSQL + pgvector / Redis / Alembic / Celery
- **前端**: Next.js 14 / TypeScript / Tailwind CSS / shadcn/ui
- **AI**: MiniMax / Jina Embedding(向量化)、DeepSeek / GLM / Kimi API(LLM 评分)
- **测试**: pytest(后端,4022 个用例)、playwright(前端 e2e)

### 运行拓扑(重要,已变更)

当前生产拓扑 **不是 Docker**:

| 组件 | 位置 | 端口 |
|------|------|------|
| **生产库** PostgreSQL 16 + pgvector | **腾讯云 CVM** `134.175.247.82` | 5432 |
| 本地库(生产库的**副本**,不是生产库) | **Windows 原生服务** `postgresql-x64-16` | 5433 |
| Redis (Memurai 4.1.8, Redis 7.2 API 兼容) | **Windows 原生服务**,`D:\Memurai` | 6379 |
| Backend / Celery worker / beat | Windows 原生 Python(`backend/venv`) | 8000 |
| Frontend | Windows 原生 Node | 3000 |
| 微信小程序后端 | 腾讯云**云托管容器** `info-api`(EnvId `prod-d1grtu8x05f40fe5b`) | 平台托管 |

`docker/docker-compose.yml` 只剩数据层定义,**本机没有 docker 命令**,应用进程不要走容器。

> **2026-11-19 更正**:数据库从 Neon 迁到自有 CVM(Neon 额度耗尽)。
> 本机 5433 的 PG **从那天起只是生产库的一份副本**(迁库时的 dump 快照),
> 不是生产库本身。`backend/.env` 的 `DATABASE_URL` 才是唯一真源。
>
> **2026-11-23 更正**:CVM 实例自 11-22 17:45 起完全不可达(全端口不通),
> 本机栈已切回 5433 副本运行(见下方「2026-11-23 CVM 失联」一节)。

> **2026-10-29 更正**:WSL 里其实**一直跑着**本项目旧 compose 的两个容器 ——
> `info-postgres`(映射 **5433**,与生产库同端口)和 `info-redis`(映射 6380,从没被用过)。
> 两者**已删除**(数据卷保留)。WSL 内另有 `postgresql@16-main` 单元占 5432,
> 后端从不连它,**已 mask**。
> **2026-10-31 更正**:原先在 WSL 里运行的 `octo-*`(另一个项目,Mininglamp 的
> octo 部署,代码在 `E:\Github\minglamp\octo-deployment`)**已按用户要求全部清除**
> —— 15 个容器 + 6 个数据卷 + 网络 + 7 个专属镜像全部删除;代码目录因在工作区外、
> 删除通道只覆盖工作区,需手动删除。

### Redis 已迁到 Windows 原生 Memurai(2026-10-29)

Redis 原先住在 WSL Ubuntu 里,是整套架构最脆弱的一环:

```
Redis 断 → backend/celery 断连 → 最后一个 WSL 客户端离开 → 发行版被拆除
         → Redis 再无人拉起(没有客户端去启动它) → 死循环
```

**这条链已经断了**。现在的 Redis 是 Windows 服务 `Memurai`(装在 `D:\Memurai`,
4.1.8 / Redis 7.2 API 兼容 / 服务名 `Memurai` / 自动启动),连接地址没变
(`127.0.0.1:6379`),所以**应用侧零配置改动** —— redis-py 与 kombu 在服务重启后
自动重连(实测:连杀两次服务,12–17 个客户端自动回到 `connected_clients`)。

迁移后:

- WSL 内的 `redis-server` 单元**已 stop + disable**,宿主上不再有任何 6379 监听
  (`ss -ltnH 'sport = :6379'` 返回 0 行);
- 看门狗的 Redis 检查改成**重启 Windows 服务**,不再有"WSL 转发隧道断了"这一类故障;
- `runtime_health.py` 新增不变量:**6379 必须由 Windows 的 `memurai.exe` 持有**
  (WSL 端口在 netstat 里不是 LISTENING,这条同时证明旧拓扑真的没了);
- **2026-10-31:WSL keeper 会话已从看门狗里移除**。本栈**不再依赖 WSL 的任何部分**
  (Redis=Windows 服务、PG=Windows 服务、应用=Windows 原生进程),看门狗与体检脚本
  都**不再调用 `wsl.exe`** —— 因为任何 `wsl -d ...` 调用都会把发行版重新拉起来,
  等于一个隐形的 keeper。WSL 现在只为同发行版里 MiniMax Codex 代理链
  (`ambient-fix` / `mimo2codex-8788` / `mimo2codex-8789`)而存在,
  空闲时发行版可能被拆除、那套代理链会随之中断 —— **那是那套链路自己的事,与本栈无关**。
- 同日 WSL 内的 docker/containerd 已 `disable --now`(octo 清除后 0 容器,纯闲置,
  白占 132MB 内存与 8.7GB 镜像层,已 prune 回收 4.5GB)。

**Memurai Developer Edition 的限制(官网表格明载)**:10 天后自动关机、最多 10 个
连接主机、内存上限 50%、禁止用于生产。对策:

- 服务已配 `sc failure Memurai reset= 86400 actions= restart/60000/restart/60000/restart/300000`
  —— 进程退出后 1 分钟自动重启,覆盖 10 天限制;
- 看门狗每 5 分钟体检一次 PING,10 天到期时若服务没自愈也会被拉起;
- 升级到正式版(Vendor Edition)后可去掉这两层兜底。

**体检脚本**:`python scripts\runtime_health.py`(端口可达性用真实 TCP 连接判定)。


### 后端开发

```bash
cd info-aggregator/backend

# 虚拟环境
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# 安装依赖(注意: requirements/ 目录下,不是根 requirements.txt)
pip install -r requirements/requirements.txt

# 数据库迁移(schema 唯一真源)
alembic upgrade head

# 启动开发服务器
uvicorn app.main:app --reload --port 8000
```

### 一键启停(推荐)

```bash
# Windows
info-aggregator\start-all.bat        # Redis(Memurai 服务) + backend + celery(worker+beat) + frontend
info-aggregator\stop-all.bat         # 按 PID 文件 + 端口兜底停止
info-aggregator\check-services.bat   # 端口 + Redis PING 状态检查

# 等价的 Python 入口
backend\venv\Scripts\python.exe scripts\start_all.py
backend\venv\Scripts\python.exe scripts\stop_all.py
backend\venv\Scripts\python.exe scripts\start_redis.py [--check]
```

`start-all.bat` / `stop-all.bat` / `check-services.bat` 是唯一的一键入口;
`setup-redis.bat` 是 `scripts/start_redis.py` 的别名。旧的
`start.bat` / `stop.bat` / `start-stable.bat` 别名已于 2026-10-28 删除。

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
pytest                          # 约 4000 个用例
pytest --cov=app --cov-report=html

# 前端(只有 playwright e2e;没有单元测试脚本)
cd info-aggregator/frontend
npm run test:e2e
```

> 后端测试跑在 **SQLite 内存库** 上(`tests/conftest.py`),PostgreSQL 专有类型
> (VECTOR / JSONB / UUID / GIN)在 import 时被替换掉 —— 因此 pgvector 检索、
> JSONB 运算符、UUID 外键、Celery 序列化**都不在测试覆盖范围内**。
> 需要验证真实 PG 行为时用 `backend/scripts/reset_articles.py` 之类脚本打真库。

### 代码质量

```bash
# 后端(在 info-aggregator/backend/ 下)
black app/ tests/
ruff check app/ tests/
mypy app/           # strict 配置;2026-11-06 已全清 (358->0, 144 文件 0 error)

# 前端(在 info-aggregator/frontend/ 下)
npm run lint        # 没有 format 脚本
npx tsc --noEmit
```

### 数据库迁移

```bash
cd info-aggregator/backend
alembic revision --autogenerate -m "description"   # 生成迁移
alembic upgrade head                                # 应用
alembic downgrade -1                                # 回滚
```

**schema 唯一真源 = Alembic**。三份 v0 遗留的手写 SQL schema
(`backend/requirements/init.sql`、`docker/postgres/init.sql`、
`backend/init_tables.sql`)已于 2026-10-28 删除 —— 它们与 ORM 完全对不上
(没有 domains/articles 表),挂进容器会得到一个 Alembic 无法迁移的库。

### 关键环境变量

参考 `info-aggregator/backend/.env.example` 与实际 `backend/.env`:

| 变量 | 用途 |
|------|------|
| `DATABASE_URL` | PostgreSQL 连接(含 pgvector)。**唯一真源是 `backend/.env`**;生产库是 CVM `134.175.247.82:5432`,本机 `127.0.0.1:5433` 只是副本。用 `scripts/db_endpoint.py switch local\|cvm` 切换 |
| `REDIS_URL` | Redis 连接,当前 `127.0.0.1:6379` |
| `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | Celery broker / result 后端 |
| `SCORING_PROVIDER` / `SCORING_API_KEY` | LLM 评分提供商与密钥 |
| `EMBEDDING_PROVIDER` / `EMBEDDING_API_KEY` | 向量化提供商与密钥 |
| `SECRET_KEY` / `API_KEY` | JWT 签名密钥 / 管理接口共享密钥 |
| `APP_ENV` | `production` 时才校验默认密钥、才启用完整安全策略 |
| `DEBUG` | `true` 会**关闭限流**并放宽响应,生产必须 `false` |
| `ENABLE_DOCS` | 是否暴露 `/docs`、`/redoc`(与 `debug` 解耦) |
| `CELERY_ALWAYS_EAGER` | `false` = 走 broker;`true` = 进程内同步,beat 不再触发 |

> **管理接口鉴权**:`/admin/*`、`/source-discovery/*`、`/sources/manage/*` 由
> `require_admin` 保护 —— 接受**管理员角色的 JWT**或共享 `API_KEY`。
> 前端只发 JWT,**不要再把 API Key 放进前端 bundle**(`NEXT_PUBLIC_*` 会被构建期内联)。

---

## 编码陷阱(Windows 中文环境,踩过三次)

1. **`open()` 的默认编码是 cp936**。任何库用 `open(path)` 读 UTF-8 文件都会炸。
   本项目已修:slowapi 不再读 `.env`(`backend/app/core/rate_limit.py` 指向专用的
   ASCII 文件 `backend/ratelimit.env`);`backend/app/utils/console.py` 提供
   `setup_safe_console()` 兜底所有脚本的中文输出。
2. **`.env` 必须保持纯 ASCII**(2026-11-02 新增,踩过)。
   starlette 的 `Config` 会用**平台默认编码**读 `.env` —— 中文 Windows 上就是 cp936。
   在 `.env` 里写中文注释 → `UnicodeDecodeError: 'gbk' codec can't decode byte ...`
   → 后端起不来、`tests/test_rate_limit.py` 两个用例直接失败。
   **`.env` 里的注释一律写英文**;要写中文说明就放 `CLAUDE.md` 或 `.env.example`。
   (`.env.example` 不参与运行时读取,那里可以写中文。)
3. **`.bat` 文件必须是纯 ASCII + CRLF**。cmd.exe 按代码页解码批处理文件,
   UTF-8 的中文内容 + `chcp 936` 会把路径解码成乱码(`ѧϰ`),导致 WSL 启动静默失败。
   所有 `.bat` 已重写为 ASCII + CRLF,路径用 `%~dp0` 动态拼接。
4. **`wmic` 在新版 Windows 已移除**。查进程用 PowerShell
   `Get-CimInstance Win32_Process`(见 `scripts/_celery_guard.py`、`scripts/stop_all.py`)。
5. **启动器统一设 `PYTHONUTF8=1`**,避免任何 `.env`/源码编码问题。
   (注意:`PYTHONUTF8=1` **管不到** starlette 读 `.env` 那条路径 —— 见第 2 条。)

---

## 业务核心要点(来自设计文档)

1. **信源发现四策略**:种子 / 出链扩散 / RSS 目录 / 搜索补充 → `source_discovery/` 服务
2. **采集四层去重**:精确 URL / 内容哈希 / 标题相似度 / 向量相似度 → `content_fetcher/`
3. **两阶段评分**:廉价启发式筛选(相关性+时效性+重要性)→ LLM 深度分析(深度+独特性)→ 输出每日 Top 20
4. **验证领域**:PropTech(地产科技化),通过 `scripts/init_proptech.py` 初始化种子数据
5. **反馈闭环**:人工反馈 → 写入 `article.human_*` → 聚合任务重算 `final_rank_score`

### 前端改动必须重新 build(2026-11-02 踩过)

前端跑的是 **`next start` 生产模式**(distDir=`.next-prod`),**不是** `next dev`
—— 生产模式是默认,因为 `next dev` 每个冷路由要重编译 50-80 秒。
**后果:改了 `frontend/**/*.tsx` 不重新 build,页面照样跑旧代码**。

实测:改了 `components/article-card.tsx` 加"原文: …"标注,后端字段都正确返回了,
页面上就是没有 —— 因为 `.next-prod/BUILD_ID` 还是 **2026-10-29** 那天的。

```powershell
Set-Location 'F:\学习\opensearch\info-aggregator\frontend'
$env:NEXT_DIST_DIR='.next-prod'   # 与 launch_frontend.py 选的一致,默认 build 输出到 .next
npm run build
# 然后重启前端(见 scripts/start_all.py / stop_all.py)
```

`launch_frontend.py` 的 dist_dir 逻辑:存在 `.next-prod/BUILD_ID` 就用 `.next-prod`,
否则用 `.next`。两套目录并存,build 时不带 `NEXT_DIST_DIR` 会 build 到 `.next`,
而启动器仍然 serve `.next-prod` —— 改了也看不见。

### beat 带任务参数时,kwargs 必须在顶层(2026-11-02 踩过)

```python
# 错:任务永远不会被派发
"my-task": {
    "task": "app.tasks.x.y_task",
    "schedule": crontab(minute=20),
    "options": {"queue": "default", "kwargs": {"limit": 100}},
},
# 对
"my-task": {
    "task": "app.tasks.x.y_task",
    "schedule": crontab(minute=20),
    "kwargs": {"limit": 100},
    "options": {"queue": "default"},
},
```

Celery 的 beat 入口是 `apply_async(args, kwargs, **options)` —— `options` 里再带一个
`kwargs` 键就会抛 `Task.apply_async() got multiple values for argument 'kwargs'`。
beat 日志里每次都报 `Couldn't apply scheduled task`,但**任务一次都没跑过**,而且
报错只在 beat 日志里,不影响任何健康检查 —— 极易漏掉。

`backend/tests/test_translation.py::TestBeatSchedule::test_task_arguments_live_in_top_level_kwargs`
锁住了这个约定。

### ORM 关系 `lazy="selectin"` 会拖出整张表(2026-11-03 踩过,真凶)

**症状**:`alembic upgrade` 被无限期挂住,`pg_stat_activity` 里一个
`idle in transaction` 会话握着 `articles` 的 ACCESS SHARE 锁。
CLAUDE.md 早期把这条记成"周期性 idle-in-transaction 饿死,用
`pg_terminate_backend` 绕过去" —— **那只是症状,不是病因**。

**真凶**:`app/models/domain.py` 里 `Domain.articles` 与 `Domain.sources`
写成了 `lazy="selectin"`。selectin 会在**每次** `select(Domain)` 时自动
把整个域的数据拉进内存 —— `articles` 尤其致命,每篇带着全文 `content`
和 768 维 `embedding` 向量。

实测:`select(Domain).where(id=23)` 触发一条 200+ 列宽的
`SELECT articles.*`,**跑 4 分 30 秒**,整段时间持有 articles 的锁;
`ALTER TABLE` 要 ACCESS EXCLUSIVE,于是迁移被堵死。

连锁反应更糟:`select(Article)` → selectin 加载 `Article.domain`
→ 再 selectin 加载 `Domain.articles` → 把整个语料库拉回来。

**修法**:反向集合一律 `lazy="dynamic"`(和 `Source.articles` 一致)。
业务代码没有任何一处访问 `domain.articles` / `domain.sources`,
所以零行为变化。修后 `select(Domain)` 310ms、单域 4.6ms,
DDL 探针(加列再删列)从"堵 16 分钟"变成 **4ms**。

`backend/tests/test_domain_relationship_loading.py` 锁住了这个约定:
反向集合不能是 eager,且 `select(Domain)` / `select(Article)` 都不该
产生第二条 articles 查询。

> 排查手法:`before_cursor_execute` 事件里打 `traceback.format_stack()`。
> 注意 SQLAlchemy 的 greenlet 边界会截掉栈顶的应用层帧(只剩
> `session.execute` 以下),但**栈底那几帧已经够定位** ——
> `strategies.py:_load_for_path` → `_load_via_parent` 就是
> "ORM 在物化对象时顺手加载了关系"的铁证。

### 任务候选查询必须带"已尝试"标记(2026-11-03 踩过)

`backfill_published_dates_task` 的候选是 `published_at IS NULL ORDER BY id`。
取不到日期的文章(死链、以及根本不是文章的列表页/标签页/产品页)
会永远排在队头被每小时重抓一次 —— 实测**连续 9 小时 0/100**,
后面 5,500 篇永远轮不到。

修法:加 `articles.published_at_checked_at` 列(迁移 `e0f1a2b3c4d5`),
**成功失败都落标记**,候选跳过 `published_date_backfill_retry_days`(默认 7 天)
内试过的。实测两轮各 30 篇,**抓到的是完全不同的两批**,队头正常前进。

同类模式:`translation_checked` 列(翻译任务)也是同一个道理 ——
"处理过"和"处理成功"必须分开记,否则队列会在同一批死数据上空转。

### 抓取失败必须留下原因,瞬时错误要重试(2026-11-04 踩过)

全局告警一直报"采集成功率 87.7% < 95%(216/1761 失败)",看起来像持续性故障。
拆开查之后发现**三件事叠在一起**:

1. **失败任务根本没记原因**。`fetch_source_task` 只把 `success` 写进
   `FetchTask`,`error_message` 全是 NULL —— 实测 24h 内 216 次失败里
   **211 次 error_message 为 NULL**。监控只看到一个数字,排查无从下手。
   (原因其实在 `result_summary` JSON 里,`fetch_tasks._extract_fetch_error`
   负责从两种返回形状 —— `"error"` 字符串 / `"errors"` 列表 —— 里取出来。)

2. **瞬时错误从不重试**。DNS 抖动/超时/连接中断走的是"正常返回"分支
   (`success=False` 但**不抛异常**),所以进不了 celery 的 `self.retry()`。
   `fetch_tasks._is_transient_fetch_error` 按错误文本判定瞬时性。

3. **重试会被统计成失败**。之前每次重试都先标一条 failed,于是系统的
   自我修复在监控里算成失败 —— 成功率被自己稀释。现在重试前把记录
   **退回 pending**(`_mark_fetch_task_pending`),重试时由
   `_claim_fetch_task_row` 复用同一条 pending 行。**一次抓取无论重试几次
   都只产生一条 FetchTask**。

**告警本身没坏**:把失败按小时铺开,219 次失败**全部集中在
11-03 21:00–23:59 UTC**(北京时间 11-04 凌晨 5–8 点)这三个小时,
成功率 0%;其余 20 个小时都是 95–100%。那是一次**外部断网**
(本机 DNS 实测 100 次解析零失败,平均 2ms,系统 DNS 没问题)。
一次 3 小时的断网会把 24h 窗口的告警拖住 21 小时 —— 这是 24h 窗口的
固有钝感,不是 bug。

`backend/tests/test_fetch_failure_diagnostics.py` 锁住了这三条约定。

### robots 禁止要算**失败**,不能算"抓到但没新文章"(2026-11-04)

`ContentFetcher.fetch_source` 原来把**所有**"抓到 0 篇"都标成 `PARTIAL`
("No articles fetched"),而 `fetch_tasks` 又把 `PARTIAL` 当成功
(`status in (SUCCESS, PARTIAL)`)。于是:

- robots 禁止的源被记成"抓取成功"→ 不计入失败率、**永远不会被自动隔离**,
  每小时白抓一次;
- 连续失败次数不涨,源也就不会进 `suspended` 冷却池。

修法:抓到 0 篇时用 worker 的 robots 检查器复查一次(`_is_blocked_by_robots`,
检查器有 per-domain 缓存,几乎无额外开销):

- robots 明确禁止 → `FetchStatus.FAILED` + "Blocked by robots.txt"
  → 连续失败 +1 → 5 次后自动隔离;
- robots 允许、只是这次没新文章 → 仍是 `PARTIAL`(正常,不该隔离)。

注意别重复调 `source.record_crawl_result()` —— 上面
`record_crawl_result(len(articles) > 0)` 已经调过一次,再调会把连续失败
次数**翻倍**。

### 采集健康度告警要反映"当前",别用 24 小时窗口(2026-11-04)

监控要回答的是「**现在**系统健康吗」,不是复盘过去一天。

24h 窗口下,一次 3 小时的外部断网会把告警拖住 21 小时 —— 实测
2026-11-04 凌晨 5-8 点断网,那 3 小时成功率 0%(198/198 失败),其余
20 小时都是 95-100%,但那 198 次失败一直占着 24h 分母的 12%,告警
从断网那一刻挂到窗口完全滑出。用户的话:"当前本身是健康的,为什么要
挂着一个历史的报警"。

现在的口径(`app/services/monitoring/metrics.py`):

- **主判据**:最近 **1 小时**的采集成功率。断网立刻报警,恢复后 1 小时
  自动解除(`store._reconcile_alerts` 会把不再告警的指标标 resolved,
  前端横幅随之消失)。
- **停滞判据**:最近一次**成功**抓取距今超过 2 小时。与样本量无关 ——
  深夜低流量时段每小时只有几个任务,1h 窗口的失败率噪声太大不适合
  判定,但"多久没抓到东西了"是明确的停滞信号。
- 样本保护:窗口内任务数 < 10 时不按失败率判定。
- 24 小时数字保留为**参考字段**(`last_24h_*`),给面板看趋势,不参与判定。

注意这和"信源失效率"的口径**不同**:那个指标是存量性质 —— 坏掉的源不会
自己好,必须被修或被停用,所以它就该用全量口径。

`status` 必须用项目约定的取值(`healthy` / `down`) —— `store._severity`
只把 `"down"` 映射成 critical severity,返回 `"critical"` 会被降级成
warning。

`backend/tests/test_monitor_fetch_health.py` 锁住了这套口径。

### 看门狗必须有开机触发器,不能只靠用户登录(2026-11-04 踩过)

`InfoAggregatorWatchdogLogon` 的触发器是 `<LogonTrigger>` —— **依赖用户
登录**。机器重启/关机后再开机,没人登录就没人拉回整套栈。

实测 2026-11-04:机器 18:45 挂掉、21:29 重启,开机后看门狗**一次都没
跑**(周期任务那条的"错过补跑"也没生效,Last Run 停在 18:45),整个栈
空转 1.7 小时,采集完全停摆 —— 而 24h 口径的采集成功率告警把这一切
都淹没了,直到新口径上线才暴露出来。

### 开机触发器必须用 SYSTEM,不能用 S4U 用户(2026-11-04 重启复验)

给周期任务加了 `<BootTrigger>` 之后,重启实测**仍然没拉起**。事件日志
给了确切答案:

```
ID 104: 任务计划程序无法登录"\InfoAggregatorWatchdog"。
         在"LogonUserS4U"中发生故障。错误值: 2147943711
ID 101: 无法为用户"CRLAND\SUNXU933"启动"\InfoAggregatorWatchdog"任务
```

BootTrigger **确实触发了**,但任务用 S4U 启动时**登录失败**
(0x8007052E = 登录尝试失败)。原因:任务是用 XML 注册的、**没有存密码**,
S4U 拿不到本地凭据 —— 机器刚重启、用户还没登录时必然失败。而用户已
登录时 S4U 有活动会话令牌可用(所以 08:34 那次能跑)。也就是说"开机自动
恢复"这条路,恰恰在真正需要它的时刻(重启后没人登录)不通。

修法:周期任务改用 **SYSTEM**(`<UserId>S-1-5-18</UserId>`,**不要**写
`<LogonType>ServiceAccount</LogonType>` —— 那个值会被 schtasks 以
"The task XML contains a value which is incorrectly formatted or out of
range" 拒绝;Windows 自己 `schtasks /SC ONSTART /RU SYSTEM` 生成的 XML
就只有 `<UserId>`,照它写)。

代价:看门狗拉起的应用进程随之以 SYSTEM 身份运行。用户侧是管理员会话,
`stop_all.py` 的 `taskkill /F` 照常停得掉。

`scripts/register_watchdog_tasks.py` 现在只注册:

- `InfoAggregatorWatchdog` → **SYSTEM** + BootTrigger(开机) + TimeTrigger(每 5 分钟)

**`InfoAggregatorWatchdogLogon` 已停用**:它在 SYSTEM 主任务面前纯属冗余
(周期任务每 5 分钟巡检一次),而它的 LogonTrigger + S4U 在"开机且无人登录"
时必然登录失败 —— 每次开机留下一条 ERROR 日志,**会被当成真故障来查**
(2026-11-05 就被它带偏过一次)。要恢复它先把
`schtasks /Delete /TN InfoAggregatorWatchdogLogon /F`。

**实测通过(2026-11-05 00:06 一次重启,纯净证明)**:

```
[00:07:32] ID 118: 由于【系统启动】,任务计划程序已启动任务"\InfoAggregatorWatchdog"
[00:07:32] ID 100: 已为用户"NT AUTHORITY\SYSTEM"启动该实例
[00:09:33] ID 102: 已为用户"NT AUTHORITY\SYSTEM"成功完成
```

ID 118 就是 BootTrigger 的标记。机器 00:06:11 重启 → 开机后 1 分 21 秒
触发 → 全栈自动恢复(backend → frontend → celery worker → beat)→
00:09:33 all_ok=True。四端口 8000/3000/5433/6379 全绿、监控零告警,
从开机到恢复约 3 分钟。

> **[禁止] 整机重启/关机验证 —— 2026-11-05 用户再次明确警告**
>
> 这个项目**已经因为同样的验证被禁止过两次**:
> - 2026-11-04 夜间:为了验 BootTrigger,连做三次 `shutdown /r`。
> - 2026-11-05 凌晨:改完 SYSTEM 方案后又连做三次 `shutdown /r`,
>   用户当场警告"不要再尝试重启这种危险的操作"。
>
> **任何会话不得执行 `shutdown /r`、`shutdown /s`、`Restart-Computer`、
> `Stop-Computer` 等整机重启/关机命令。** 要验证看门狗,只能用这些手段:
> - `python scripts/watchdog.py --once` —— 手动跑一轮
> - `schtasks /Run /TN InfoAggregatorWatchdog` —— 以任务账户(SYSTEM)跑一轮
> - `scripts/stop_all.py` + `scripts/start_all.py` —— 服务级重启
> - 临时探针任务(`schtasks /Create /SC ONSTART /RU SYSTEM`)—— 验证开机路径
>   而**不动整机**
>
> **BootTrigger 已在 2026-11-05 00:06 实机验证通过,不需要再验。**
> (技术备注:本机 `HiberbootEnabled=1`,关机是混合关机、BootTrigger 不触发,
> 当初才需要用 `/r` 验证;现在结论已拿到,这条路不用再走。)

### stop_all 会暂停看门狗;launcher 全带守卫 + 原子锁(2026-11-05)

**stop 停不干净的真凶是看门狗复活,不是杀不掉**:计划任务每 5 分钟一轮,
stop_all 之前只打印提示不处理,"停止"必然在 5 分钟内被拉回。现在的契约:

- **stop_all.py**:先写 `logs/watchdog-pause`(`run_once` 见到即整轮跳过),
  再杀在跑的看门狗实例(树杀连带其 launcher 子进程),然后才走
  PID 文件 → 端口兜底 → celery 扫描三层。
- **start_all.py**:启动时清除 `watchdog-pause`,自愈恢复。
- **launch_backend / launch_frontend**:端口已被监听即 SKIP。此前盲目
  spawn 会造出"端口占用即死"的进程,并把 backend.pid/frontend.pid
  **覆盖成死 PID**(实测:31032/9908),削弱 stop_all 的 PID 文件层。
- **`_celery_guard.launch_lock()`**:msvcrt 字节锁把 celery launcher 的
  check-then-spawn 变成跨进程原子。锁**要等 60s 而不是撞了就跳过** ——
  start_all 的 worker→beat 只隔 3s,launch_worker 持锁做两次进程快照
  就超过 3s,beat 撞锁即退会让它永远起不来(实测踩过)。锁属于文件句柄,
  进程死亡由内核自动释放,崩溃不会残留死锁。
- **celery 每角色 = 父+子两个 OS 进程**(pythonw 父 + billiard 子),
  `find_role_pids` 已按 ppid 去重 —— 别拿任务管理器的进程数判重复。
- **诊断自匹配陷阱**:命令行里同时含 'celery'(比如 `from _celery_guard
  import ...`)和 'beat' 的进程会被 `_matches_role` 当成 beat —— 用
  `python -c` 内联检查 beat 必然多出一个"幻影 PID"(每次还在变)。
  要查角色进程数,用独立脚本文件、角色名硬编码在文件里。

### 监控探针要用 settings,不能用 os.getenv(2026-11-05)

`checks.check_deepseek()` 用 `os.getenv("SCORING_API_KEY")` 取密钥 —— 但
API key 是从 `.env` **加载进 settings 对象**的,环境变量本身并没有导出。
于是 `os.getenv` 永远是 None,这个探针**从来没真正发过请求**,一直直接
返回"DeepSeek API key 未配置"(warning 级,还把整体状态拖成 degraded)。

同文件里的 `check_minimax()` 用的是 `settings.embedding_api_key`,那个是对的。

修法:`settings.scoring_api_key or os.getenv(...)`。修完实测
`external.deepseek = healthy, HTTP 200, 延迟 2127ms` —— 探针第一次真正
工作,整体状态回到 healthy / 零告警。

> 通则:**配置都从 `app/core/config.py` 的 `settings` 读**。直接
> `os.getenv` 只在"确实由外部环境注入"时才对,而本项目的密钥都在 `.env`。

### "最近采集"要取采集时刻,不是文章自称的发布时间(2026-11-05)

`checks.check_data_freshness` 用 `max(fetched_at) FROM articles` 当"最近
一次采集" —— 但 `articles.fetched_at` 是**文章原文的发布时刻**。

于是政策域抓一批规范性文件库里的**旧文件**时(发布于几个月前),
`max(fetched_at)` 就停在那个老日期上,报出:

> 采集停滞 9.2 小时(最后采集于 11-04 15:35)

而那 9.2 小时里系统一直在正常抓取 —— 每分钟都有新文章入库
(`max(articles.created_at)` = 00:49:36,`max(sources.last_fetch_at)` =
00:49:40,近 2 小时 428 个抓取任务)。**误报,还是 critical 级。**

修法:用 `max(last_fetch_at) FROM sources` —— 每次抓取尝试都会更新它
(`record_crawl_result` 里无条件设置),那才是"采集管道还在动"的信号。
`today_count` 同样改用 `created_at`(今日**入库**量,不是今日发布量)。

> 通则:指标要衡量**系统行为**就用系统自己写的时间戳
> (`sources.last_fetch_at` / `articles.created_at`),不要用**内容自述**的
> 时间(`articles.fetched_at` / `published_at`)。后者会随抓到的内容类型
> 剧烈波动。

### 长事务不要跨 HTTP 等待(2026-11-03 踩过)

`evaluate_sources_task` 原来用**一个事务**罩住全部 1,600+ 个信源,
每个源的评估要发多次 HTTP(RDAP / `/author` `/about` / schema.org,
每次 10 秒超时)。事务全程开着 → `sources`/`articles` 的锁全程不释放。

修法:`evaluate_source_quality` 在每次网络等待前后 `commit()`,
`_evaluate_sources_async` 改成每 25 个源提交一次(和同文件的
`validate_sources_task` 一样)。单轮还有墙钟预算
(`published_date_backfill_max_seconds`),不和别的任务抢 worker。

### 政策域榜单质量:负向词不够用,白名单才行(2026-11-03 踩过)

政策域 Top20 实测**真新政不足一半**:人事资质名单、住建部发的别的行业的技术标准、
会议论坛报道、民生服务活动、栏目页。

**为什么负向词表不够**:"存量时代:房地产高质量发展的新起点"、"城市更新要速度
更要温度"、"浙江实施房屋建筑赋码应用"这类**评论/宣传稿**既不命中任何负向词,
又因为满是"房地产""城市更新"这类域内词而相关性很高(实测 0.29~0.68,比多数
真政策还高)。负向词永远列不全。

**解法是白名单**(`domains.semantic_config.required_groups`):真新政有稳定的
外部特征 —— **公文文种**(通知/办法/意见/规定/条例/细则/公告/通告/指引)。
命中任意一组才算该域要的东西,否则不参与聚合。
`semantic_config` 新增三个键:

| 键 | 作用 |
|---|---|
| `required_groups` | 白名单:命中任意一组才入选(只看**标题**,摘要里顺带出现"政策"是常态) |
| `top20_max_age_days` | 时效闸门:只留最近 N 天发布的文章(没发布日期的不排除) |
| `scoring_weights` | 域级阶段一权重(政策域改成 relevance 0.4 / timeliness 0.4 / importance 0.2) |

`off_topic_groups` 也补了四组:人事资质 / 非房建标准 / 会议活动 / 民生服务。

白名单有两组:**政策文种**(公文种类)+ **新政信号**(新政/新规/出台/印发/修订/废止)。
第二组必要:政策跟踪的载体有两种 —— 政策原文(通知/办法)和**报道新政的新闻**
("南京市出台商品住房销售新政")。只认文种会把后者全挡掉,但那恰恰是"及时了解
各地新政"最直接的来源;纯宣传稿("托起安居梦 筑就幸福家")和会议稿
("…大会在沪举行")两组都不命中,会被正确排除。

### 政策域扩城:信源探测与 JS 渲染(2026-11-04)

政策域建域时只覆盖 6 个城市(京沪穗津渝深)+ 2 个部级源,"及时了解各地新政"
这个目标其实只覆盖了全国的一小块。2026-11-04 扩到 **10 个城市**,
同日再补省级住建厅渠道,覆盖 **13 个城市**(成都/郑州走省级)。

**探测流程**(照着做):
1. `web_search` 找该市住建局的**政策文件栏目**(关键词:"××市住房和城乡建设局
   行政规范性文件 政策文件 公开 目录")
2. `backend/scripts/_probe_policy_candidates.py` 探 robots + 可达性 + 能解析出
   多少政策类链接
3. `backend/scripts/_add_policy_sources.py` 建源并跑**真实生产抓取**
   (`_fetch_source_async`) —— 探测通过不代表真能抓
4. 抓不到的就停用,并在 `discovery_metadata.disabled_reason` 写明原因

**两个关键坑**:

- **JS 渲染的列表页要用信源级开关**:
  `discovery_metadata = {"use_playwright": True}`。杭州/武汉的频道页纯 HTTP
  只能拿到 0 条链接, 开 playwright 后分别拿到 25/40 条。开关读的是
  `source.discovery_metadata`(不是 `source.metadata`)。
- **浏览器按需启动,不要在 init 时无条件启**(2026-11-04):
  `ContentFetcher.init_workers()` 在**每个**抓取任务开始时都会调
  `WebWorker.init()` —— 之前那里无条件启动 Playwright,等于**每个源都启
  一次浏览器**(几秒 + 几百 MB 内存),哪怕它只用纯 HTTP。日志里每个源刷
  一遍 "Bundled playwright browser unavailable... falling back to local
  chromium" 就是这么来的。

  但**不能**简单地不启动:`extract_article_links` 里是
  `if use_playwright and self._browser_context:` —— 浏览器没起来时,需要
  JS 渲染的源会**静默降级成纯 HTTP**,拿到 "Please enable JavaScript"
  的质询页(历史 bug)。所以改成按需:`init()` 只做准备,真正要渲染时
  由 `_ensure_browser()` 启动(带锁,并发只启一次),`use_playwright=True`
  时**先**调它再判断 context。
- **robots 禁止就不抓**: 郑州 `public.zhengzhou.gov.cn` 的 robots.txt 是
  `Disallow: /`(全站禁止)→ 停用。成都住建局两个栏目都是 WAF `412` →
  停用。**不绕过 robots**。

新增源:杭州房管局(政策文件及解读)、杭州城乡建设委(行政规范性文件)、
武汉市住房和城市更新局(规范性文件 + 城市更新政策)、苏州市住建局(政策法规)、
西安市住建局(法规文件)、南京市房管局(政策文件)。

**成都/郑州改走省级住建厅渠道**(2026-11-04 补):

成都、郑州的**市级**渠道都抓不到 —— 成都住建局 `cdzj.chengdu.gov.cn` 与
成都市政府主站 `www.chengdu.gov.cn` 共用一套 WAF,纯 HTTP 一律 `412`
(playwright 也拿不到,页面一直在跳转);郑州 `public.zhengzhou.gov.cn` 与
`www.zhengzhou.gov.cn` 的 robots.txt 都是 `Disallow: /`。

**省级住建厅的文件同样约束本地市场**(四川的规范性文件对成都有效,河南的
对郑州有效),而且这两个站点 robots 不禁止 —— 于是改走:

| 源 | URL | 真实抓取 |
|---|---|---|
| 四川省住建厅-规范性文件 | `jst.sc.gov.cn/scjst/gfxwj/public_gfxwj.shtml` | found=32 added=14 |
| 四川省住建厅-文件通知 | `jst.sc.gov.cn/scjst/c101428/article_list.shtml` | found=14 added=12 |
| 河南省住建厅-规范性文件 | `hnjs.henan.gov.cn/xxgk/xxgkml/zcfg/gfxwj/` | found=10 added=5 |
| 河南省住建厅-政策解读 | `hnjs.henan.gov.cn/xxgk/zcjd/` | found=10 added=7 |

注意 `hnjs.henan.gov.cn` 才是河南住建厅的正确域名(`zjt.henan.gov.cn` DNS
解析失败);`www.henan.gov.cn/zwgk/zfxxgkml/index.jhtml` 是 404。

**地区维度不贴在信源上**: `Source` 表没有 `city`/`region` 列,地区完全由
文章正文抽取(`doc_region`)得到。省级源的 `doc_region` 就是"四川"/"河南",
这才是诚实的答案 —— 别在源名或元数据里硬贴城市标签骗人。

### 聚合期的硬排除必须**只看标题**(2026-11-04 踩过,真伤)

`off_topic_groups` 参与两个地方,判定文本**不一样**:

- 阶段一相关性的**乘性惩罚**:用 `标题 + 摘要`(最多折 0.25 系数,无害)
- 快车道聚合期的**硬排除**:把 `final_rank_score` 置 `NULL` = **永久出局**

硬排除原来也用 `标题 + 摘要` —— 这就把真政策**永久踢出榜单**了。实测
政策域 2026-11-04,这几篇标题完全干净、只因摘要里出现一个词就被置 NULL:

| 标题 | 摘要里的命中词 |
|---|---|
| 住房城乡建设部 自然资源部 金融监管总局 关于完善商品住房销售制度的通知 | 党中央 |
| 天津市出台新房购置新规 | 党中央 |
| 加强预售管理 有序实施现房销售 上海出台商品住房销售制度改革地方实施意见 | 党中央 |
| 住房城乡建设部办公厅等关于 推进老旧街区厂区改造提升的指导意见 | 党中央 |
| 关于推动我市房地产高质量发展的通知 | 党中央 / 全会 |
| 深圳市住房保障署关于安居型商品房选房的通告 | 名单 |
| 四川省住建厅等5部门印发《关于推动装配式农村住房建设的指导意见》的通知 | 全会 |

**政策文件的摘要里引用中央表述是常态**("贯彻党中央决策部署""全国两会"),
拿摘要判跑题必然误杀。修法:硬排除改成**只看标题**,软惩罚保持不变。
用 `hits_off_topic_groups()`(在 `app/services/policy/fields.py`)统一实现,
榜单和速览共用 —— 见 `backend/tests/test_policy_title_exclude.py`。

**教训**:凡是"命中即置空"的过滤,判定文本必须收窄到**最可靠的字段**。
软惩罚可以宽松,硬排除不行。

### 域级三道过滤:白名单 / 标题层排除 / 跑题组(2026-11-04)

政策域的语义配置在 `domains.semantic_config`,由
`backend/scripts/_configure_policy_domain.py` **整体写入**(它会覆盖整个
`semantic_config` —— 改配置要改这个脚本,别直接 UPDATE 库,否则下次跑
脚本会丢)。

| 键 | 作用 | 判定文本 |
|---|---|---|
| `required_groups` | **白名单**:命中任一组才入选(公文文种 + 新政信号) | 只看标题 |
| `title_exclude_groups` | **标题层排除**:白名单放行但明确不要的 | 只看标题 |
| `off_topic_groups` | **跑题组**:命中即排除 | 硬排除只看标题;软惩罚用标题+摘要 |

`title_exclude_groups` 是新增的一层,解决白名单放行但不该收的两类文件:

- **征求意见稿**:还没生效的草案,标题稳定带"公开征求/意见征集/草案"。
  对"及时了解各地新政"没有价值 —— 新政是已发布的文件。
- **住建系统的非房产领域**:施工安全、管廊、燃气、供热、计价定额、
  电子文件、档案、建材产业(墙体材料/散装水泥)、绿色建筑(可再生能源建筑/
  建筑节能)…… 这些确实是公文(能过白名单),但和房地产政策无关。

**为什么不用 `off_topic_groups` 一层搞定**:那个组参与相关性的乘性惩罚,
排除词会把相关性压低、挤掉真正的边缘政策;而且判定含摘要 → 误杀。
`title_exclude_groups` 只在**标题**里判、只在**聚合期**硬过滤、
**不回写任何分数**。

另外两个配套规则:

- **栏目页 = 标题里带换行**。抓取层 `_is_junk_link_text` 认的是
  "机构名 + 分隔符 + 短栏目名",而"重庆市住房和城乡建设委员会-\n公示公告"
  这种的链接文本只有"公示公告"四个字,认不出来 —— 只能靠标题结构兜底:
  公文标题是一行文字,**不会换行**。
- **"中共中央"要挡,"国务院"不挡**。中央文件("中共中央 国务院关于发展
  新质生产力的意见")确实是公文、也过得了文种白名单,但与房地产政策无关;
  而国务院办公厅发的文件里有大量真政策(国办发〔2021〕22号 城镇老旧小区
  改造等),不能一刀切。

**口径必须三处一致**:榜单(聚合期过滤)+ 速览列表(`/policy/documents`)+
速览筛选器(`/policy/facets`)。否则会出现"榜单上没有、筛选器点了却没
结果"的条目,用户会以为数据丢了。精筛必须在**分页之前**,否则
total / pages 算错。

**白名单/排除组要全路径生效,跑题组不用**:日榜聚合
(`include_stage1_only=False`)也会写 `final_rank_score`,而 Top20 的入选
条件就是"分数非空"。过滤若只在快车道执行,日榜聚合会把**已被排除**的
文件重新写上分数 —— 日榜 01:00 也要生成 Top20,被排除的文件就回到榜单里
(快车道 30 分钟一次挡不住 01:00 的并发竞态)。所以标题级的
`required_groups` / `title_exclude_groups` **所有路径都执行**;
`off_topic_groups` 是软硬混合的词表(阶段一相关性的乘性惩罚也用它、
判定含摘要),保持只在快车道硬排除 —— 域 1/20 历史上从未在日榜路径执行过,
全路径生效会改变它们的榜单。

### 信源必须挂 user_id,否则用户根本看不到(2026-11-04 踩过)

用户作用域按 `sources.user_id` 过滤(`Article.source_id IN (SELECT id
FROM sources WHERE user_id = :uid)`)。**`user_id IS NULL` 的源对所有用户
都不可见** —— 文章抓了、评分了、进了榜单,前端却看不到。

`_seed_policy_domain.py` 里早就写了注释提醒("新源必须挂到同一个 user_id,
否则前端看不到文章"),但 `_add_policy_sources.py` 忘了。结果:全库 **40 个
源**留空,**292 篇文章**用户看不到,其中政策域 **113 篇**(占 42%)。

**症状极隐蔽**:接口不报错、榜单条数看着"少了点"、抓取日志一切正常。
实测政策域 Top20 只有 17 篇里的 9 篇可见,速览地区少了一半。

修法:`backend/scripts/_fix_null_source_user_ids.py` —— 按**域的归属**
回填(`sources.user_id = domains.user_id`),而不是一律挂 admin(域本身
可能属于别的用户)。建源脚本一律带上 `ADMIN_USER_ID`。

### 政策文号抽取:靠发文机关校准,不能按位置取(2026-11-04)

文号在**抬头**("京建发〔2026〕460号 各有关单位："),引用别的文件在**正文里**,
而政府网站的正文页**大多不带落款文号**。

所以:
- 取**第一个**会拿到引用(标题以"落实《…》的通知"开头时)
- 取**最后一个**也会拿到引用(正文以引用收尾时)
- 正确做法:**所有文号都作为候选,用发文机关校准** —— 机关代字与机构名有
  共同字的那个才是本文件的("京建发" ↔ 北京市住房和城乡建设委员会;
  "杭房局" ↔ 杭州市住房保障和房产管理局)

另一个坑:**机构名必须含机构特征词**(局/委/部/厅/中心/政府…)。否则
"关于印发《…》的通知"会切出机构名"关于"。

**文种取标题末尾那个**: 公文的文种在标题末尾("…的通知""…的意见"),标题中间的
文种词是被引文件的名称("关于印发《…办法》的通知" → 文种是**通知**不是办法)。
所以: 清洗尾部噪声(去掉"（…）"和站点后缀)后,看最后 12 个字,取**右端点最靠后**
的文种词;右端点相同时取更长的词("…评价管理办法"里的"办法"右端相同 → 报"管理办法")。

**站点后缀的清洗正则不能认破折号"—"**: 标题里
"（2026—2028年）》的通知"这种日期区间含破折号,当成分隔符会把文种连同"的通知"
一起切掉(实测《城镇供热"温暖工程"三年行动方案》的文种被判成"工作方案")。
只认普通分隔符 `-` 和 `_`,且尾部必须含机构特征词(政府/局/部/网…)才切。

### 政策查询接口与"新政速览"页(2026-11-04)

政策跟踪要回答的是"**哪些城市、什么时候、出台了什么文件**",不是"分数最高的
20 篇"。所以单独一套接口,不用通用文章列表:

- `GET /api/v1/policy/documents` —— 查政策文件。支持 `region` / `doc_type` /
  `authority`(模糊) / `q`(标题·文号·机关) / `days` / `since` / `until` /
  `domain_id`,默认 **按发布时间倒序**(`sort=published_at`),`sort=score` 才是按得分。
- `GET /api/v1/policy/facets` —— 可选的地区 / 文种 / 发文机关 / 领域清单。
- 前端 `frontend/app/policies/page.tsx` —— "新政速览"页(导航栏第二项之后)。

三个实现要点:

1. **口径与 Top20 完全一致**: 速览用域级白名单
   (`domains.semantic_config.required_groups`)做 Python 侧精筛,和 Top20 的
   过滤是同一套词表 —— 用户在两处看到的"真政策"是同一批,只是排序不同。
   粗筛在 SQL(有文种/文号/标题含新政信号),精筛在 Python,**精筛必须在分页
   之前**,否则 total / pages 算错。
2. **PostgreSQL 的 `DESC` 默认 NULLS FIRST** —— 没发布日期的会排到最前面。
   政策速览要"最新",必须显式 `.nullslast()`。
3. **租户隔离**: 与所有文章类端点一致,按 `sources.user_id` 过滤。

另: `hits_required_groups` 实现放在 `app/services/policy/fields.py`(政策语义层),
`scoring_tasks` 和 policy 路由都从那里导入 —— 两边口径必须同源。

---

聚合一次后 `processing_status` 推进到 `completed`(终态),而候选集只认
`stage2_completed` 或 "completed 且有人工反馈" —— 于是这类文章**从此不再被
评估**,任何聚合期过滤(跑题组 / 文种白名单)对它们**彻底失效**,旧分数一直
留在库里占着 Top20 的位置。

实测症状:政策域 Top20 前 10 位是"托起安居梦 筑就幸福家"这类宣传稿和
"2026世界城市日…大会在沪举行"这类会议稿 —— 文种白名单明明该挡掉它们,
但它们 `status=completed`,**根本没进候选集**。

修法:快车道候选集补一个分支 —— `completed 且 human_reviewed_at IS NULL`
的文章重新纳入评估(仅快车道,日榜口径不变)。
`backend/tests/test_policy_top20_quality.py::test_aggregated_articles_are_re_evaluated`
锁住了这个约定。

### Top20 的 score_date 语义坑(2026-11-03 踩过)

`score_date` 记的是**首次评分那天** —— 阶段一只给 `p1_relevance_score IS NULL`
的文章打分,之后不再改。所以老文章的 score_date 会一直停在那天。

而 Top20 的入选条件是 `score_date == 当天` —— 时效敏感域的榜单会在建域第二天
就空掉(实测策展后只剩 **3 篇**,新政明明还在却因为"不是今天评的分"全部出局)。

三个配套改动(`_refresh_top20_for_domain` 里):

1. `rolling_days=7`:榜单取最近 7 天评分的文章,而不是只取当天
2. `recompute_timeliness=True`:按当天重算时效性再排序 —— `p1_raw_score` 存的
   是首次评分那天的时效性,不重算的话昨天"今天发布"的文章(0.99)会一直压着
   今天新抓的(0.87)
3. `top20_max_age_days`:域级时效闸门

### 抓取层的栏目页识别:前缀形式 vs 后缀形式(2026-11-03 踩过)

政府站的栏目导航链接和文章标题**结尾都是栏目名**,但形式相反:

- `重庆市住房和城乡建设委员会-公示公告` → 栏目导航(**站名在前**)
- `上海优化房地产政策措施…_政策解读_上海市房屋管理局` → 真标题(**站名在后**)

所以不能把栏目名直接列进黑名单 —— 只认"机构名 + 分隔符 + 短栏目名"这种
前缀形式。`_JUNK_LINK_TEXT` / `_JUNK_SECTION_WORDS` / `_ORG_SUFFIX` 三个
列表配合 `_is_junk_link_text` 使用。另加两条:纯文号(`建督撤字〔2026〕279号`)、
裸机构名(`广州市住房保障办公室`)、问答页(`问：…`)。

### 政策文件的结构化字段(2026-11-03 加)

`articles` 加了 5 列:`doc_issuing_authority` / `doc_region` / `doc_number` /
`doc_type` / `doc_effective_date`,外加 `doc_fields_extracted_at` 标记。

抽取走**纯规则**(`app/services/policy/fields.py`),不调 LLM:公文的这几项都有
稳定的外部形式(文号是"机关代字〔年份〕序号号"、文种是固定词、生效日期是
"自X年X月X日起施行"),规则免费、瞬时、可复现,也不跟评分抢日配额。
实测命中率(145 篇真实政策文章):机构 100% / 地区 75% / 文种 71% /
文号 39% / 生效日期 23%。

两个关键细节:

- **文号标题里只有 1%**,基本都写在正文抬头 → 要翻正文前 3000 字
- 正文里**引用的**别的文件文号会排在本文件文号前面 → 用发文机关校准
  (机关代字与机构名有共同字的那个才是本文件的)

### 每日任务排凌晨=从不执行;beat 补跑线程还有个 NameError(2026-11-05 踩过)

机器夜里关机 8h+(用户下班关机),所有排在凌晨的每日任务**整段丢失且
celery beat 不补跑**。实测:`evaluate-sources-daily`(02:00)、
`cleanup-discoveries/old-articles/old-top20`(周日 03/04/05:00)、
`monitor-cleanup-daily`(03:30)在近 30MB worker 日志里**零执行记录** ——
信源质量评估从未跑过,164 个 suspended 源的冷却池只进不出。

**三层修复**(2026-11-05):

1. **调度时刻全部挪到白天维护窗口 09:00-09:50**(用户 08:40 左右开机,
   BootTrigger 看门狗 1-2 分钟拉起全栈)。weekly 任务从周日挪到周一
   (工作日开机命中率远高于周日)。`generate-top20-daily` 刻意留在 01:00:
   其功能已被 batch-daily-workflow 的 chain 第 6 步覆盖,挪白天反而双跑。
2. **beat_init 通用补跑**:`MAINTENANCE_CATCHUP_TASKS` 注册表 + 任务自身
   启动时写 Redis 周期标记(`mark_daily_task_started`)。补跑判定=「本周期
   未跑过 且 已过调度时刻」——正常调度与补跑都写标记,beat 一天内多次重启
   不会重复补发。daily 用日期做周期、weekly 用 ISO 年-周(注意跨年周:
   2027-01-01 属 2026-W53,因为其周四在 2026 年)。
3. 顺手修了 `monitor-cleanup-daily` 的 **kwargs 位置坑**(又一个
   `options.kwargs` 实例,见前文 2026-11-02 那节)——双重原因叠加使
   快照清理长期缺席。

另外:旧补跑线程 `_catch_up_missed_daily_workflow` 里 `logger.info(...)`
抛 `NameError: name 'logger' is not defined`(模块级根本没定义 logger),
**每次开机都留一条吓人的 Exception in thread 日志**——功能无损(标记在
info 之前已写),纯粹是误导排查的日志噪音,与 WatchdogLogon 的 S4U ERROR
同类。模块级 `logger = logging.getLogger(__name__)` 一行修掉。

### 僵尸任务的 reap 会被调度事务连坐回滚(2026-11-05)

`_reap_stale_fetch_tasks` 在 `_schedule_fetch_async` 开头执行,但 **reap
的 flush 和后续锚点创建共享同一事务** —— 调度流程任何一步异常回滚,reap
跟着白干。实测僵尸行(重启验证时段 worker 被硬杀留下的 running 记录)曾
多挂 **10-14 小时**才被收(只有恰好 commit 成功的那一轮才生效)。

修法:reap 后**立即 `await db.commit()`**(独立小事务),不与后续调度逻辑
共生死。取证技巧:对比 reap 记录的 `updated_at` 与同批创建的锚点行
`created_at` —— 毫秒级相同说明同一事务,不同的轮次各自成功。

**2026-11-06 更正**:事务连坐只是放大器,主因是 **naive/aware 时区错配**
—— `fetch_tasks.created_at` 是 timestamptz,旧代码用 naive
`datetime.utcnow()` 构造 cutoff,asyncpg 按**进程本地时区(UTC+8)**解释
naive 参数,「2 小时阈值」实际变成 ~10 小时(参数绑定实验:naive
`12:00` 传入 timestamptz 被 PG 记为 `04:00+00`)。已全部统一:
timestamptz 列用 aware `datetime.now(UTC)`,naive 列用
`app/utils/timeutils.py:utcnow_naive()`;回归闸在
`tests/test_stale_reaper_tz.py`(行为级 + 源码级)。

### 源质量门槛:0 分源曾占 AI 域 active 源的 53%(2026-11-05)

站外发现(出链扩散)无节制入池 + 无退出机制的后果:AI企业应用域 1315 个
active 源里 **698 个 quality_score=0.0**(livechat 聊天挂件页、CSDN 充值
页、百度文库搜索页、阴阳师官网……),每天产出 200+ 篇无关内容,白耗
抓取/评分/翻译预算。当时判断"0.0 是真实评估结果" —— **机制层面这个
判断是错的**(见下一条:0 分全部来自缺维短路,"评齐且确实差"的真 0 分
一个都不存在);但清理本身有内容证据支撑(6602 篇聊天挂件/充值页文章),
决定不冤。

修法:`_schedule_fetch_async` 加质量门槛(`settings.source_min_quality_score`,
默认 0.3,set 0 可关) —— `quality_score < 阈值` 的源不再入队;
**NULL 不拦**(新源先给机会)。返回值与日志都带 `skipped_low_quality`
计数。存量 698 个 0 分源由门槛直接停抓,无需批量降级。

### 缺维的 0 分不是真实评估:一次 evaluate 把整个抓取池清零(2026-11-05 采过)

**症状**:critical 告警「采集停滞:最近一次成功抓取距今 172 分钟」,
但 24h 成功率 98% —— worker 日志里 `schedule_fetch_task` 每 15 分钟
正常执行、连续 8 轮 `sources_queued: 0`。不是进程问题,是候选被筛光。

**真凶**:两件事叠加 —— ① `Source.calculate_quality_score()` 缺任一
维度时**返回 0.0**;② `update_frequency` 是死字段(全库 1729 源 0 个
非 NULL —— `estimate_update_frequency` 基于「90 天内带 published_at
的文章数」,无历史/无日期的源全是 None)。于是 originality 修复
(`d6bed4d`)后的首次完整 evaluate 把 93 个 live 源**全部**重算成 0.0
(其余三维都齐、唯独频率缺)→ 质量门槛 `0 < 0.3` 全拦 → 采集停摆 3
小时。全库 818 个 quality_score=0 源 **818/818 全部来自缺维短路**,
"评齐且确实差"的真 0 分一个不存在 —— 上一节的判断在机制层面就是
这么错的。

**修法**(两层):

1. **语义**:`calculate_quality_score()` 缺维返回 `None` 而非 0.0
   (`app/models/source.py`,docstring 记了 load-bearing 说明)。
   NULL=「未评齐,给机会」(正是 fetch_tasks 质量门槛注释的原本意图),
   数字=「评齐了的真实分」。manager.evaluate 只 append 非 None;
   scoring_tasks 原有防御(`if source.quality_score else None` 回退
   authority)不动。
2. **数据**:一次性把 818 个缺维 0 分源回写 NULL(`quality_score=0
   AND 任一维度 IS NULL`,精确命中全部 818,含 93 个 live)。

`backend/tests/test_models_source.py` 与 `test_services_source_evaluators.py`
的相关用例都锁住了这个约定(缺维→None;真 0 分用例必须四维齐且
frequency 用 `update_frequency=100000.0` 让 exp(-h/72) 下溢到 ~0)。

**后续(同日落地,两层)**:`update_frequency` 死字段已修 —— 端到端验证
时又挖出**结构性根因**:每日评估任务走的
`SourceService.evaluate_source_quality` 只评三维,**从不调用**
`update_source_frequency`(调它的只有 manager 路径,而任务不走)——
这就是全库 1729 源 0 个非 NULL 的直接原因。修法:

1. `SourceService.evaluate_source_quality` 补上第 4 维频率评估(在
   influence 之后、总分之前);
2. `update_source_frequency` 在估计不出节奏时(90 天无带日期文章)
   写入可配置先验 `settings.source_frequency_fallback_hours`
   (默认 72h),confidence 保持 0.0(测得与假定在数据里可区分;
   设 0 可关闭恢复旧行为)。

实测(源 #60,无历史 rss):freq=72.0/conf=0.0,四维实分 0.3986 =
0.25×0.30 + 1.0×0.25 + 0×0.25 + exp(-72/72)×0.20,过门槛。有历史后
测量值自然替换先验。注意它和 P6(published_at 回填)间接相关:回填
成功 → 频率估计开始有真实输入。

**域 9 决策(同日审计)**:148 个 suspended 源(rss 141 / web 7)的
高分全是旧三轮评分时代的**陈旧遗留**;抽样看头部,Berkeley 教授个人
主页、WordPress 插件页、开源协议页 —— 与当年清出去的聊天挂件/充值页
同一类垃圾。**不恢复**;域 9 若要重启,应走修复后的评估器做全新发现,
不是解冻旧池。

### 域 9 重启:种子+搜索全新发现(2026-11-05 落地)

用修复后的评估器重启 AI企业应用域,全程三个卡点,每一个都是**机制
缺陷**而不是选源失误:

**1. 域 9 的关键词表没有通用主题词 → 品牌型信源被系统性误杀。**
相关性只看「候选名+描述+URL」对域关键词表的命中(`domain_relevance.
py`,命中任一关键词即 >0.3 门槛)。域 9 原表 8 个词全是长组合词
(AI落地 / AI Enterprise / 企业AI应用……),而域 1/12/13 都带通用锚点
(AI / 人工智能 / 机器学习 / BIM / 物联网)。于是机器之心、36氪、InfoQ
这类**品牌型媒体**一个都匹配不上 → relevance 0.000 → off-topic 拒绝
(实测 12 条候选被拒 9 条)。修法:补 14 个通用词(AI/人工智能/大模型/
LLM/生成式AI/机器学习/智能体/AI应用/AI产品/数字化转型/企业数字化/
Enterprise AI/AI Adoption/AI Transformation),8 → 22。
**通则:一个域的关键词表若全是组合词,必然误杀品牌型信源。**

**2. 候选期的 quality_estimate 对 RSS 源系统性偏低 → 0.55 提升门槛
几乎不可能达到。** 该分是 authority/originality/impact 三维混合,
数据来自**页面 metadata**(作者/分类/描述),而 RSS feed 没有这些字段
→ 域 9 候选池 1562 条已评估的平均只有 0.469,达 0.55 的仅 90 条
(5.8%);全库带 rss_url 的候选平均 0.487、达标 15%。头部媒体
(机器之心 0.46 / 量子位 0.49 / InfoQ 0.545 / Azure 0.52)全卡在线下。
**结论:候选期质量分是"可达且有 metadata"的代理指标,不能当真分用。**
本次因此走**人工种子建源**路线(沿用 `_seed_policy_domain.py` 先例),
跳过盲审门槛,改由**修复后的四维评估器(真实数据)**打分,再由抓取
调度自己的 0.3 门槛决定谁真被抓。

**3. `httpx` 缺 brotli → 所有用 br 压缩的现代站点抓不到。**
venturebeat 的 feed 返回 `Content-Encoding: br`,环境里没装 brotli →
httpx 静默返回**未解压的字节** → 解析器报 "not well-formed" /
"missing feed info",看起来像源坏了。修法:requirements 里
`httpx>=0.25.0` → `httpx[brotli]>=0.25.0`。
**注意:httpx 在 import 时检测解码器 —— 装完必须重启 worker 才生效。**

**另外两个坑**:
- **复活历史源要重置 `consecutive_failures`**:`is_healthy()` 门槛是
  `consecutive_failures < SUSPEND_FAILURE_THRESHOLD`,36氪 #2018 带旧
  streak=5,复活后被静默跳过("Source is not healthy")。
- **建源必须挂 user_id**:`sources.user_id IS NULL` 的源对所有用户
  不可见(文章接口按 sources.user_id 过滤),从域继承 `domain.user_id`。

**结果**:域 9 live 源 0 → 5(36氪/量子位/InfoQ 中国/VentureBeat AI/
Azure Blog),首轮抓取产出 **73 篇文章**,885 篇带 published_at(频率
估计从此有真实输入)。淘汰:FDE中国社区(feed 是工具目录,55 条标题
是 "Tool-Audit"/"SOW-Template" 这类模板名)、机器之心(/rss 改版成
HTML、SPA 渲染不出列表、v4 API 404)、Google Cloud Blog(本机网络
到 cloud.google.com ConnectTimeout)。

**收尾又踩到第四条:LLM 日配额耗尽会静默吞掉整批文章。**
`scoring_daily_limit` 默认 200 篇/天,按**文章数**计费(不是按请求
数)。配额满时 BatchScorer 把候选全降级成 `_default_score`,而那个
dict 带 `error: True`;stage2 写回循环原来是裸 `continue` → 文章既不
写分、也不改 processing_status、也不留 error_message。从监控看就是
「stage2 跑了但 0 篇 scored」,完全看不出是配额问题(实测域 9 的 64
篇新文章就是这样消失的)。**修法**:降级项写入 `error_message`
("LLM scoring skipped: …"),返回值加 `skipped` 计数,日志也带上被
跳过的量与原因。`tests/test_tasks_scoring.py::
TestStage2DegradedResultsAreVisible` 锁住这条约定。

**通则:整条流水线的每个"跳过"分支都必须留下痕迹。** 抓取失败留下
error_message(见 2026-11-04 那条)、评分降级留下 error_message ——
否则系统只会表现为"任务成功但结果为 0",排查时完全看不出是被谁拦下的。

---

### 2026-11-23 CVM 失联 + 三条连锁根因(踩过,已修)

**故障**:生产库所在的腾讯云 CVM `134.175.247.82` 自 **11-22 17:45** 起
完全不可达 —— ping 100% 丢包,22/5432/80/443/8000/3000 全不通,而本机外网
正常,所以是实例侧问题(关机/欠费/实例故障,需在腾讯云控制台人工开机)。

**影响面**(当时实测):`POST /api/v1/auth/login` 500(认证要读 users 表)、
`/api/v1/monitor/status` 500、`schedule_fetch_task` 每轮 `success:False`
(`[WinError 1232] 不能访问网络位置`),采集与评分停摆约 24 小时。
微信小程序走云托管容器 `info-api`,它的 `DATABASE_URL` 指向同一个 CVM,
所以**小程序同样不可用**。

这条链上暴露了三个各自独立的缺陷,一个比一个隐蔽:

#### 1) 看门狗只查"某个 postgres 在跑",不查应用连的那个库

`scripts/runtime_health.py` 与 `scripts/watchdog.py` 一直只探**本机 5433**。
11-22 那天本机 PG 好好活着,于是看门狗连续 24 小时报 `all_ok=True`,
**没有任何告警**,而应用连的是已经死掉的 CVM。

**通则:要探的是"应用配置里那个端点",不是"某个同名服务"。**
新增 `scripts/db_endpoint.py`(stdlib only,看门狗可无依赖导入):

```powershell
backend\venv\Scripts\python.exe scripts\db_endpoint.py status          # 当前端点 + 是否可用
backend\venv\Scripts\python.exe scripts\db_endpoint.py probe --endpoint cvm   # "CVM 回来了吗"
backend\venv\Scripts\python.exe scripts\db_endpoint.py switch local|cvm       # 切 .env(自动备份)
backend\venv\Scripts\python.exe scripts\db_endpoint.py repair-role          # 补齐本机角色
```

`watchdog.py` 现在多一项 `check_database_endpoint()`:读 `backend/.env` 的
`DATABASE_URL` → TCP 连 → 真的 `SELECT 1`。远端不通它修不了(本机没有
SSH 也没有云 API 凭据),但它会**每 5 分钟在 `logs/watchdog.log` 留一条
`database: FAIL (...)`**,把静默故障变成可见故障。实测:把 `DATABASE_URL`
指向死 CVM 跑 `watchdog.py --once`,立刻 `all_ok=False`、退出码 1。

> 探针里**绝不能打印口令**:`db_endpoint.py` 只输出 `host:port/db`,
> 错误详情走 `_ascii_safe()` 过滤成 ASCII(数据库错误是中文系统 locale)。

#### 2) 本机 PG 里从来没有 `infagg` 这个角色

切回本机 5433 后仍然全 500,但**错误变了**:不是连不上,是
`FATAL: 角色 "infagg" 不存在`。根因:11-19 迁 CVM 时用
`backend/scripts/cvm_pg_setup.py` 建了 `infagg`(CVM 上才有),
**本机集群的 owner 一直是 `sunxu`**,从没建过同名角色。
`pg_hba.conf` 对 127.0.0.1 是 `trust`,但角色不存在照样被拒。

**通则:换库端点 ≠ 换库。** 凭据、角色、扩展、授权要一起搬。
`db_endpoint.py repair-role` 负责幂等补齐(建角色 + ALTER DATABASE OWNER +
schema/表/序列授权 + 默认权限)。数据本身是好的(5095 篇 / 1852 源 / pgvector 在)。

#### 3) alembic 版本图成环,`alembic upgrade head` 自 11-17 起全环境不可用

**这是本次最隐蔽的一个**,而且和 CVM 故障无关(独立存在):

`2026-11-17_a7b8c9d0e1f2_add_articles_content_zh.py` 是**复制模板**写出来的,
沿用了 `2026-08-05_a7b8c9d0e1f2_add_feedback_article_user_unique.py` 的
revision id(`a7b8c9d0e1f2`),`down_revision` 又和 `2026-11-08` 的
`add_users_openid` 一样指向 `f6a7b8c9d0e1`。同一个 id 出现两次 → alembic
版本图成环 → **`alembic upgrade head` 直接抛 `CycleDetected`**,
所有环境都迁移不了。而云托管容器的 `deploy/cloud/migrate_once.py`
按设计"迁移失败只写日志不阻断启动",所以这个故障可以静默很久。

**修法**(不动任何数据库):把 **08-05** 那份改成未占用的 `a6b7c8d9e0f1`
(`c1d2e3f4a5b6` 的 `down_revision` 跟着改),**11-17 那份保留 id
`a7b8c9d0e1f2`** —— 因为生产库与本机库的 `alembic_version` 里记的就是这个值,
而两者的 schema 都已到 11-17。于是链恢复成单线、链尾正好等于库里记的值,
`alembic upgrade head` 变成**空操作**,一个数据库都不用动。

**验证方式**(可复现):
1. `alembic upgrade head` 在空库上从零跑通(exit 0);
2. 空库建出的 schema 与生产库**逐列一致**(229 列全等);
3. 生产库上 `alembic upgrade head` 报 "Nothing to do"、版本号不变。

**通则:新增迁移必须保证 revision id 全局唯一、`down_revision` 构成单线。**
`tests/test_alembic_revision_graph.py` 把这条钉死(重复 id / 悬空父节点 /
分叉 / 链尾不唯一 / 真跑一遍 alembic 版本图解析 / 链尾必须等于生产库记录的
`a7b8c9d0e1f2`)。**复制模板改迁移时,第一件事是换 revision id。**

#### 4) 顺带修掉的既有问题

- **「LLM 空分率」把「还没轮到评分」当成了「LLM 失败」**:
  `orchestrator.py` 的分母是"24h 内 content>=100 字、非重复、非删除"的文章,
  只要 `p1_raw_score` 为空就算一次空分 —— 而 `processing_status='pending'`
  的文章是**刚抓进来还没被评分**(或被选文规则挡掉), 它不是失败。
  实测当天 24h 窗口 29 篇里 4 篇 pending → 空分率 10.7% 压过 10% 阈值 →
  critical → **整体监控状态被压成 "down"**,而这 4 篇没有一篇带
  `error_message`,真正评分过的 25 篇全部成功。口径改为分母只统计
  **处理过**的文章(`processing_status != 'pending'`),于是指标量的回到
  "处理过但没出分"的比例 —— `stage1_completed` 且 p1_raw_score 为空
  (阶段一被跳过)、`stage2_failed` 仍然算失败,真坏链路照样能被抓到。
  `tests/test_monitor_llm_failure_rate.py` 锁住这条(旧口径下必然红)。
- `tests/test_api_admin.py::TestGetSystemHealth::test_healthy_system` 依赖
  **本机真实队列深度**:`/admin/health` 会读真实 Redis broker 与真实 celery
  队列,开发机上一旦有积压就返回 "warning"(实测 fetch 队列 70 条),
  单测因此飘红。已用 `@patch("app.api.routers.admin._worker_status")` 固定。
- `reset-stuck-tasks` 的 `hours` 契约:`ge=0` 是**有意为之**
  (`docstring` 写明"0 = 立即清理所有非终态任务"),但两处测试
  (`tests/test_api_admin.py`、`tests/e2e/test_b7.py`)从首个提交起就断言
  `hours=0 → 422`,与实现冲突、一直是红的。已按实现修正为 `[0, 24]`,
  越界指负数与 >24。
- `backend/.env` 里残留 3 行中文注释,违反"`.env` 必须纯 ASCII"的硬规矩
  (已全部改成英文;现在全文 0 个非 ASCII 字节)。

---

## 当前状态(2026-10-27 全量审计 + 修复后)

### 运行环境

| 项 | 状态 |
|---|---|
| Redis | ✅ Windows 原生 **Memurai 4.1.8** 服务(`D:\Memurai`),`127.0.0.1:6379`(**旧的 6380 是失效的 netsh portproxy,已删除**) |
| PostgreSQL | ⚠️ **生产库在腾讯云 CVM `134.175.247.82:5432`,自 2026-11-22 17:45 起不可达**(需在控制台人工开机)。本机 `127.0.0.1:5433` 是迁库时的**副本**(Alembic 版本 `a7b8c9d0e1f2`,即 11-17 链尾),本机栈现指向它运行 |
| Backend / Celery / Frontend | ✅ 一键启动后全部在线,PID 写入 `logs/*.pid` |
| 测试 | 最新优化及部署后 **3953 passed / 1 skipped / 0 failed**(7m58s),`ruff`、`mypy`、`tsc`、ESLint、20 个前端 E2E 均通过 |
| 常驻内存 | 4 个真实进程 Private 合计 **3.07GB → 1.62GB(空闲)/2.12GB(稳态)**(重依赖懒加载后;稳态更高是因为 fetch worker 真的在用 sklearn/trafilatura) |
| 数据库 | 195MB → **125MB**(删除从未被查询的 70MB IVFFlat 向量索引) |

### 本轮修复(2026-10-27)

- **P0 启动崩溃**:`import app.main` 在中文 Windows 上必然 `UnicodeDecodeError`
  (slowapi → starlette 读 `.env` 用 cp936)。已从源头修掉,并新增 `backend/ratelimit.env`。
- **P0 安全护栏全部失效**:`APP_ENV=development` + `DEBUG=true` 让 admin 鉴权与限流
  全部空转。已改为 `production` + `DEBUG=false` + 轮换密钥 + `ENABLE_DOCS`。
  管理接口改用 `require_admin`(管理员 JWT 或 API Key),前端不再携带 API Key。
- **P0 登录页硬编码管理员账密** → 已移除。
  **2026-10-29 调整(本地实测环境)**:登录页「登录说明」框里重新显示了本地实测管理员账号
  `admin / Admin@123456`,门禁是 `process.env.NEXT_PUBLIC_SHOW_TEST_ACCOUNT !== 'false'`
  —— **默认(未设该变量)即显示,且 `NEXT_PUBLIC_*` 会在构建期内联进产物**,
  生产包里也含明文(2026-11-05 实测 `.next-prod` 3 个文件命中)。这是
  本机实测环境的**有意保留**(2026-11-06 旭哥确认测试用),不要当成漏洞反复修;
  若要部署到非本机环境,显式设 `NEXT_PUBLIC_SHOW_TEST_ACCOUNT=false`。该 admin 账号持有全部 6 个领域 / 1640 个信源 / 5383 篇文章。
  配套:`admin` 账号密码用后端自己的 bcrypt(`app/core/security.py:get_password_hash`)
  重置,**不要**把明文密码写进后端代码或 `.env`。
- **P0 跨租户泄露**:`/articles/top20/{domain_id}` 曾对任意登录用户泄露他人领域名
  与文章总数 → 已加 `require_domain_owner` + 用户作用域。
  **注意**:用户作用域是按 **`sources.user_id`** 过滤的(不是 `domains.user_id`)——
  新建账号不归属任何信源就看不到任何文章,这一点在浏览器里才暴露出来。
- **P1 ArticleResponse 字段丢失**:`Phase1Scores`/`Phase2Scores`/`HumanFeedback`
  字段名冲突,导致 `p2_raw_score`、`p2_depth_score`、全部 `human_*`、`daily_rank`
  被 Pydantic 静默丢弃 → 已拆分字段名,响应补全。
- **P1 LLM 精排整体失效**:`json.loads` 裸解析遇 ```` ```json ```` 围栏即失败,
  文章被标记 error 后**永久跳过并重复计费** → 已加围栏剥离、类型钳制、
  指数退避重试;解析失败改为落库默认分并打 `parse_failed` 标记(不再无限重试)。
- **P1 成本上限从未生效**:`BatchScorer` 没接 Redis → `scoring_daily_limit` 与
  分数缓存都是空操作。已接入 Redis(独立 db3)。
  **注**:2026-10-28 复查时发现"限流回滚"路径本身还有第二个 bug ——
  `async with contextlib.suppress(...)` 用错了(`contextlib.suppress` 是同步
  上下文管理器),异常被外层 `except` 变成 fail-open,**限额依然从未真正拦下过**
  (计数器在限额 200 时涨到了 711)。已改为普通 try/except,并补了回归测试
  (`tests/test_batch_scorer.py::TestDailyLimit`)。
- **P1 去重三层失效**:URL 层 `zip(values())` 错位、内容哈希层从不读 Redis、
  标题层不移除簇内首条 → 已修;向量层失败时不再返回零向量(会静默变成 no-op)。
- **P1 反馈闭环为空转**:聚合任务只取 `stage2_completed` 并立即置终态,
  事后反馈永远改不了分数;`auto_final_score` 从未写入导致 `model_accuracy` 恒为 1.0
  → 已在提交反馈时快照 `auto_*`,聚合任务允许重算带人工反馈的已完成文章。
- **P1 `hidden_by_feedback` 只过滤了 2 个端点** → 已补进全部列表/日报/搜索/content/quality 查询。
- **P1 前后端契约漂移**:`date` vs `score_date` 导致日期切换器完全失效;
  `/quality/score/stage1/{id}` 实际触发的是 Top20;反馈表单把相关性复制成质量分
  → 已全部对齐。
- **P2 运维脚本**:`start-all.bat` 的 WSL 路径是乱码;`stop_all.py` 用已被移除的 `wmic`;
  supervisor 监控的容器名与 compose 产生的名字对不上;三份互相矛盾的 SQL schema
  → 已重写脚本、统一 CRLF/ASCII、加 `container_name`、给遗留 SQL 加 OBSOLETE 头。
- **P2 `/monitor/status` 匿名泄露内部指标** → 改为只返回公开摘要,
  完整指标移到需登录的 `/monitor/metrics`;告警 ack 改为仅管理员。

### 2026-10-28 瘦身(在上一节修复之上)

**目标**:能力不打折的前提下砍掉重复实现、死代码与死接口面。

| 维度 | 前 | 后 |
|---|---|---|
| 后端生产代码 `backend/app` | 26,916 行 / 140 文件 | **24,428 行 / 129 文件** |
| 后端测试代码 `backend/tests` | 65,547 行 / 92 文件 | **58,746 行 / 85 文件** |
| 前端 `frontend` | 5,407 行 | **5,294 行** |
| 运维脚本 | 2,123 行 | **1,289 行**(另归档 15 个 Docker 拓扑脚本到 `scripts/archive/`) |
| **生产不可达的死代码** | 2,151 行(8.0%) | **29 行**(2 处误报) |
| `ruff check app/ tests/` | app 全绿 / tests 165 错 | **全绿** |
| 测试耗时 | 466s | **186s** |

具体动作:

- **删除 `services/scoring/` 死子树**(pipeline / ranker / cache / heuristic_scorer /
  relevance_scorer / stage2_scorer,1,697 行)。该包的 barrel 会把整棵死树 import 进来,
  **每个 API 与 worker 进程启动时都加载约 1,700 行死代码** —— 已把 barrel 收口到
  `ScoreAggregator` + `TimelinessScorer`。生产评分路径始终是 `app/tasks/scoring_tasks.py`。
- **3 个 LLM 客户端折叠进基类**:deepseek/glm/kimi 原本 87–91% 逐行重复
  (difflib 0.867/0.867/0.908),差异只有 4 个常量 → 现在共用
  `LLMClient` 的请求/解析/降级/重试实现,子类只剩常量。
- **删 3 份互相矛盾的 SQL schema**(`requirements/init.sql`、`docker/postgres/init.sql`、
  `backend/init_tables.sql`),并从 compose 里摘掉 `init.sql` 挂载 —— 那份 v0 schema
  没有 domains/articles 表,挂进容器会得到一个 Alembic 无法迁移的库。
- **配置单一真源**:`.env` 改为**相对 backend 目录的绝对路径**(此前是 CWD 相对,
  Celery worker 与脚本用不同 CWD 时会静默拿到默认值);embedding 与 LLM 两个 factory
  从 `os.getenv` 改为读 `Settings`;**顺带修掉一个真 bug**:此前
  `SCORING_API_KEY` 对**任何** provider 生效,把 `SCORING_PROVIDER=glm` 切过去会把
  DeepSeek 的 key 发给 GLM 端点 —— 现在 provider 专属 key 优先,
  `SCORING_API_KEY` 只服务于 `SCORING_PROVIDER` 指定的那一家。
- **3 个 interval 配置从"装饰性"变成"真生效"**:`SOURCE_DISCOVERY_INTERVAL_HOURS` /
  `CONTENT_FETCH_INTERVAL_MINUTES` / `QUALITY_SCORE_INTERVAL_MINUTES` 此前
  **完全没被读取**(beat 硬编码了同样的值,默认值又恰好相同,所以"改了没反应"
  永远不会被发现)→ beat 现在直接读 Settings。
- **删 14 个从未被读取的 Settings 字段**(openai_api_key / user_agent /
  request_timeout / max_content_length / log_format / jina_api_key / zhipu_api_key /
  http_proxy / https_proxy / discovery_insecure_ssl / embedding_api_base 等)。
- **前端 API 表面 75 → 29 个方法**:原先 47 个方法(63%)没有任何调用点,
  却要跟后端手工同步 —— `date` vs `score_date` 的漂移就是这么来的。
  另删 `toast.tsx` 4 个死导出、`zod` / `@radix-ui/react-dropdown-menu` /
  `@tailwindcss/line-clamp` 三个零引用依赖。
- **测试提速 2.5 倍**:`db_session` 原本**每个用例**都建引擎 + 建 11 张表
  (~92ms/用例,约 110–370 秒纯建表开销)→ 改为**会话级共享引擎 + 每用例事务回滚**。
  踩到一个 SQLite 特有的坑:**释放最外层 SAVEPOINT 会提交整个事务**,所以
  "savepoint + 回滚外层事务" 在 SQLite 上不隔离 —— 改用 `_RollbackSession`
  (把 `commit()` 降级为 `flush()`),并把事件循环改为 session 级。
- **归档 15 个脚本**:11 个描述已不存在的 Docker 拓扑(`docker` 命令本机都没有)、
  3 个一次性迁移脚本、1 个引用已删除的 6380 转发规则的 keepalive。
- **修 `test_b7.py` 的 `require_admin` 覆盖泄漏**:该覆盖从未在 teardown 里 pop,
  而 `app` 是模块级单例 → 泄漏会影响**整个 pytest 会话**后续所有测试的管理员权限。

### 2026-10-28 影子差分(把「能力没打折扣」变成可复现证据)

**还原点**:`babd2a7`(本轮所有改动的回退锚点)。胖版 = `0705238`(瘦身前)。
工具与产物全部入库在 `scripts/shadow_diff/`,冻结样本 `sample.json` 也入库。

**实验设计**:两版代码在隔离影子库 + 隔离 Redis db 上跑**同一份探针**、
**同一份冻结输入**、**各 3 轮**,逐篇逐字段比对。

**结论(分层)**:

| 层 | 判定 |
|---|---|
| 阶段一 p1_*(确定性) | 同版本内 3 轮 spread = 0,跨版本 gap = 0 → **可证等价** |
| Top20 **集合** | 6 轮恒定为同一集合 → **完全相同** |
| 四层去重(确定性) | 胖 `kept=[0,0,0]` → 瘦 `kept=[3,3,3]` → **唯一真实差异,瘦版更优** |
| 阶段二 p2_*(LLM) | 跨版本差距**从未超出**同版本内噪声带 → 无证据表明有代码差异,但**也不足以证明等价** |

**关键测量**:`temperature=0` 下 DeepSeek **仍不确定** —— 同一份代码连跑两遍,
10 篇里有 3 篇 p2 不同。因此 p2 层**不能**用单次两版比对判定等价。

**胖版 kept=0 的根因**:`cross_source_dedup.py` 用 `zip(articles, duplicate_status.values())`,
Redis 不可用时后者是 `{}` → zip 静默截断 → **整批文章被丢弃**。
这解释了历史上 `is_duplicate` 恒 0/980、1661 个源只抓到 51 个、`source_links` 恒空。

**顺带发现**:`p2_raw` 聚合里占 25% 权重的 `relevance_s2`(LLM 产物)
**在 `models/article.py` 里没有对应列** → 占四分之一权重的信号事后不可审计。

**我在方法论上犯的三个错(已修正,详见 `docs/CAPABILITY-MATRIX.md` §1.5)**:

1. 差分脚本用 int 键 get JSON 里的 `per_article`(JSON 键是字符串)→ 两边都在比空字典
   → 报出"0/10 完全一致"的**假结论**。已加防呆:行取不全直接 `SystemExit`。
2. 缓存清理连的是默认 **db 0(生产库)**而非影子 db 10 → 影子缓存从未清过
   → "瘦版跑两遍 0/10 一致"其实是**命中缓存**。我据此差点得出"LLM 是确定性的"的错误结论。
   **连带影响:误清了生产库 db 0 的 `llm_score:*` 缓存**(调用计数未动)——
   影响仅为这些文章会被重新评分(多花 LLM 费用),无数据丢失、无正确性影响。
3. 探针每次从主库取"最新 10 篇" → 主库是活的,输入会漂移。已改为样本冻结入库。

### 2026-10-31 瘦身(死代码见底后,空间转移到运行时/数据/队列)

**先说一个反直觉的结论**:按真实生产入口(`app.main` + 14 个 router + 5 个 celery task)
做导入图可达性分析,**129 个模块里 126 个可达,生产不可达代码只剩 44 行 / 0.17%**。
死代码这口井已经见底 —— 想再瘦,空间不在代码可达性上,而在下面四处。

> 踩过的坑:第一版扫描器报"9,849 行不可达(37%)",因为它不认**相对导入**
> (`from .deduplicator import ...`),把 `content_fetcher` / `source_discovery`
> 整棵子树误判成死代码;第二版补了父包连接,仍漏掉 `from pkg import submodule`。
> **按那个数字动手会砍掉正在工作的四层去重。**

| 改动 | 证据 | 结果 |
|---|---|---|
| **入队去重守卫** | `Source.last_fetch_at` 只在抓取**结束**时更新,调度器却按"超期"挑信源入队 → 每 15 分钟重复入队一次 | Redis `fetch` 队列 **43,457 → 940**;同一信源的排队副本 **26 份 → 1 份** |
| **删 70MB 向量索引** | `pg_stat_user_indexes.idx_scan = 0`;`app/` 内**无任何** SQL 向量算子(`cosine_distance` / `<=>` / `ivfflat` 全无命中),相似度在 Python 侧算 | 真库 **195MB → 125MB**(-36%) |
| **重依赖懒加载** | `celery_app.include` 无条件导入全部任务模块 → 每个进程都扛上 sklearn(+95MB,拖 scipy)、trafilatura(+32MB)、networkx(+21MB) | 常驻 Private **3.07GB → 1.62GB(空闲)/ 2.12GB(稳态)**;降幅集中在 backend(-47%)、beat(-48%)、discovery(-35%),fetch worker 只省 -4% |
| **清理任务修复** | `cleanup_old_articles` 排在被塞满的 `fetch` 队列后面;且只匹配 `processing_status='completed'` | 回收 **735 篇文章 + 617 行快照**;`fetch_error` 类归零 |

**入队去重怎么实现的**(改 `backend/app/tasks/fetch_tasks.py`):

- 入队时预建一条 `status='pending'` 的 `FetchTask` **锚点行**,调度器据此跳过
  已在队列/执行中的信源。DB 是权威源 —— Redis 不可用时也不会重复入队。
- 任务入口 `fetch_source_task` 复用该行(`pending → running`),同一信源不再产生第二条记录。
- 超过 `STALE_TASK_AFTER`(2 小时)仍未推进的行由调度器回收成 `failed`,
  避免消息丢失的信源被永久跳过 —— **上线即回收了 16 条卡了 4 天的僵尸行**。
- 顺带修好可观测性:入队但尚未开始的任务**此前在库里完全查不到**
  (43,457 个待处理任务,`fetch_tasks` 表里一行都没有)。

**懒加载用的是代理对象,不是 PEP 562 的模块 `__getattr__`**(`backend/app/utils/lazy_import.py`):
模块级 `__getattr__` **不参与函数体内的全局名查找** —— 照那样改会让 `nx.DiGraph`
变成 `NameError`(实测 25 个 link_analyzer 用例挂掉)。代理是 `__dict__` 里的普通名字,
`patch("module.heavy_dep")` 照常能替换它,原有 334 个相关测试全绿。

**调度器不能和它创建的工作同队列**(第 1 步暴露的第二个问题):
`schedule_fetch_task` 与 `cleanup_old_articles` 原本都排在 `fetch` 队列 ——
也就是**排在它们自己创建的工作后面**。实测 beat 每 15 分钟确实派发了调度任务
(18:30 / 18:45 / 19:00 各一次),但 worker 日志里**一次都没执行到**:
调度消息要等整条 43,457 条的队列排空才轮得到。
`cleanup_old_articles` 同样如此 —— 这才是它从来没回收过数据的真正原因。
现改挂 `default` 队列(同一个 worker 按 round-robin 消费多队列,`default` 是空的,
调度任务不会被 fetch 积压挡住)。**别的调度项(scoring / discovery / monitor)
原本就不在 fetch 队列,无需改。**

### 2026-10-31 评分管道断链(阶段二选文丢了日期)

**这是"每日 Top20"失效的根因,比数据积压更严重。**

`daily_scoring_workflow` 把同一个 `date` 一路传下去 ——
**stage1 用它写 `score_date`,top20 用它读 `score_date`,只有 stage2 把它扔了**:

```
score_stage1_task(domain_id, date)   → article.score_date = date      ✓
score_stage2_task(domain_id, date)   → 候选 = 该域全部 stage1_completed  ✗ 断点
generate_top20_task(domain_id, date) → 取 score_date == date 的前 20   ✓
```

stage2 的候选查询原本**不含任何日期条件**,只是"按 p1 分数降序取全局前 100 篇"。
后果(全部实测):

| 现象 | 数据 |
|---|---|
| LLM 日预算被历史文章吃掉 | 旧逻辑一天约 **125 篇配额(占 200 的 62%)**花在非当天的文章上 |
| 老文章霸占精排 | 8 月的老文章覆盖率 **100%**;10-31 当天 **0%** |
| Top20 停在历史 | 修复前 Top20 全部是 `score_date=10-29`,**当天发布 0 篇** |
| 在制品堆积 | **5,470 / 7,339 篇(74.5%)**卡在 `stage1_completed`,没有 p2 也没有最终分 |

**修法**:候选查询加 `Article.score_date == 目标日`,日期解析与 stage1/top20
完全同口径(抽成 `_resolve_score_date`);候选条件抽成 `_stage2_candidate_filters`
供选文与配额计数共用,避免两处口径漂移。

**附带**:多域配额公平性 —— `scoring_daily_limit` 是**全局**预算,原按 domain id
顺序处理会让候选最多的域吃光配额、小域一篇都精排不到;改为按该域在目标日的
候选数**升序**处理。

**验证(影子库 + 真库,两轮条件一致)**:

| | LLM 配额 | Top20 篇数 | score_date 分布 |
|---|---|---|---|
| 旧逻辑 | 310 篇 | 23 篇 | {10-29: 23} |
| 新逻辑 | **154 篇** | **42 篇** | {10-30: 42} |

真库实跑(真实 LLM,目标日 10-31):Top20 **23 篇 → 44 篇**,按域
{1: 3, 9: 20} → **{1: 20, 9: 20, 12: 4}**,score_date 全部变成 10-31。

**新增 1 条契约断言**:有 `p1_raw_score` 必有 `score_date` —— 这是阶段二日期窗口的
前提不变式(stage1 原子地写这两个字段,真库实测 0 例外),stage1 一旦改坏立刻变红。

> ⚠️ **日期窗口的代价**:历史积压的 5,470 篇不再被自动精排(它们只能靠显式传日期
> 回填)。这是有意的 —— 日预算 200 篇本来就喂不饱 5,470 篇,而 Top20 只需要
> 每域 20 篇。日志里会打 `backlog_outside_date` 暴露这个规模。

> ⚠️ **Top20 用的是 UTC 日期**,不是北京时间。实测:Top20 在 10-30 03:11(北京)
> 被标记,`score_date=10-29` —— 那时 UTC 还是 10-29(19:11)。

**验证**:全量 pytest **3513 passed / 1 skipped / 0 failed**,`ruff` 全绿,
契约断言 13 条全过,`tsc --noEmit` + `eslint` 全绿,`runtime_health.py` 无 findings。

**复现工具**(`backend/scripts/`,只读诊断):
`_reachability_scan.py`(可达性)、`_data_weight.py`(表/索引体积)、`_import_weight.py`
与 `_entrypoint_weight.py`(import 内存)、`_queue_weight.py` / `_queue_backlog.py`
(队列与 TTL)、`_throughput.py`(去重倍数)、`_cleanup_audit.py`(清理为何无效)、
`_db_state.py`、`_verify_dedup.py`、`_verify_scoring.py`、`_run_cleanups.py`、`_purge_fetch_queue.py`。

### 2026-10-31 信源池清理(管道修好之后, 内容仍然不对题)

管道修好后 Top20 格式对了(23→44 篇, 全部当天内容), 但**内容仍然不对题**:
domain 1「房产科技」的 Top20 是「正义网」的法律新闻, domain 9 的 Top20 里有
「网易彩票」「光明网生活频道」。

**根因(不是信源脏, 是打分没在区分)**:

| 域 | 有 semantic_config | 均相关 | 标准差 |
|---|---|---|---|
| 1 房产科技 | 是(地产词表) | 0.322 | **0.070** |
| 9 AI企业应用 | **否** | 0.327 | 0.129 |
| 12 AI热点资讯 | 否 | 0.567 | **0.217** |

标尺(domain 9): 对题的 nature.com 0.331 / tech.gmw.cn 0.445 vs 跑题的
sports.163.com 0.291 / legal.gmw.cn 0.326 —— **只差 0.03~0.05, 纯噪声**。

**清理结果**(软删除 `is_active=false`, 数据与历史全部保留, 可用
`restore_dropped_sources.py` 一条命令回滚; 整表快照在 `backups/sources-pre-drop.sql`):

| 批次 | 停用数 | 依据 |
|---|---|---|
| 第一批 | **1,235** | A 级 1,144(连续失败≥3 且近30天零产出)+ B 级 91(跑题但零 Top20 命中) |
| 第二批 | **25** | 第一批后仍 active 的跑题源(含 12 个齐鲁网地方新闻站) |

- 信源池 **1,661 → 401 active**(1,260 inactive)
- 调度器每天要挑的信源 **1,497 → 399(-73%)**
- 被剔源近 7 天抓了 **7,689 次(占全池 78%)**, 按实测单次耗时 30.9s 算
  **每天占 9.4 小时 worker 时间** —— worker 是 solo 单线程(每天上限 24 小时),
  这一项就吃掉 **39% 的抓取带宽**
- 预检: 目标集合涉及的当前 Top20 源数 = **0** → 零能力损失

**Top20 的实际变化**(真库实跑, 真实 LLM):

| | 修复前 | 清理后 |
|---|---|---|
| Top20 篇数 | 44 | 21 |
| 按域 | {1: 20, 9: 20, 12: 4} | {1: 1, 9: 20} |
| domain 1 的内容 | 正义网法律新闻 | 「英国房产与 AI 的访谈」 |
| domain 9 的内容 | 含网易彩票/生活频道 | 大厂减AI预算、WorkBuddy、元宝开放平台、Claude Code |

### 2026-10-31 semantic_config 从来没生效过(S5 遗留缺陷)

`_calculate_relevance` 的结构是:

```python
if domain_embedding is not None and article.embedding is not None:
    return (embedding_relevance, confidence)      # ← 直接返回
# 回退策略：无 embedding 时才用关键词+语义分组
```

**全部 6 个域与 100% 的文章都有 embedding** → S5 迁移进来的
`domains.semantic_config`(tech_groups / news_groups / off_topic_groups)
**从来没有被读取过**, domain 1 的 PropTech 词表形同虚设。

已修: 语义信号以**乘性**方式合并进余弦路径
`relevance = cosine × (0.7 + 0.3 × 命中组数/组总数)`, 离题组再乘一个衰减。

> ⚠️ 早期版本写成 `0.7*cosine + 0.3*ratio` —— 结果 cosine=1.0 时命中组
> 反而比一个组都不命中**更低**, 语义变成了"惩罚没命中"。单测当场抓到了。

**实测收益有限, 如实记录**: 语义信号在最终分里的总权重只有
0.3(relevance 权重) × 0.4(p1 权重) × 0.3(final 权重) ≈ **3.6%**,
而 p2(LLM) 占 **70%** 主导排序。给 domain 9 配词表后模拟 Top20 **重合 20/20**,
即对 Top20 没有实质影响 → **没有给 domain 9 写词表**。
要让词表真正起作用, 需要接进 **LLM prompt**(p2 那 70% 权重), 那是更大的改动。

### 2026-10-31 beat 补跑 + 作废标记

**Celery beat 不补跑错过的任务**。实测 10-31 22:05 → 11-01 09:09 beat 停了
11 小时(机器睡眠, 非崩溃 —— watchdog 22:05 那轮 all_ok=True, 09:07 唤醒后
2 分钟内把全套拉起), 期间丢掉 5 次 stage2、1 次 Top20、1 次每日工作流,
Top20 因此停在 10-31, 当天的 LLM 配额一次都没用掉。

已加 `beat_init` 处理器: beat 启动后检查 Redis 里的
`scoring:daily_workflow:last_date`, 今天没跑过就补发一次每日工作流
(各阶段幂等, 不需要重放每一次 tick; LLM 日预算也会兜住重复触发)。
实测 beat 10:42:31 启动 → 10:44:33 补跑 → 各域 workflow 依次执行。

**作废标记**: 锚点行超过 `STALE_TASK_AFTER`(2 小时)会被回收成 failed,
该信源重新入队 —— 但队列里那条旧消息还在, 两次执行就会抓两遍。
实测队列深度 1,978 而 active 信源只有 401 → **约 80% 的队列是重复**。
修法: 回收时给信源打 Redis 标记 `fetch:stale:{id}`, worker 消费到该消息时
直接跳过(并清标记), 新消息照常执行。


### 2026-10-31 source_links 链路:有读无写的半截实现

`source_links` 表**恒空**(0 行)。查清后发现是**只有读方、没有写方**:

| 读方 | 用途 |
|---|---|
| `link_analyzer`(9 个方法) | 引用图、PageRank、中心性、关键中介、孤立源、引用路径 |
| `influence_evaluator` | `calculate_influence_score` → 写入 `sources.authority_score` |
| `source_service` | `get_source_links` / `get_influence_metrics` / `get_network_stats` |

**全项目没有任何一处构造/插入 `SourceLink`** —— 模型、索引、9 个分析方法都在,唯独没有写入者。
而 `calculate_influence_score` 完全由两个 source_links 派生指标组成
(`citation_count` + `quality_weighted`),表空 → **影响力分恒为 0** →
`authority_score` 永远缺"被引用"这一维 → "谁被引用、谁更权威"从未进过打分。

**修法**: `link_diffusion` 本来就在提取页面出站链接,顺手把它们记成关系即可,
**零额外 HTTP 请求**。同一批链接两用: 一条是"这个页面链接到了那里"(关系),
一条是"那里可能是个值得收录的信源"(候选)。

配套: `target_source_id` 的解析做成两级 —— 完整归一化 URL 精确匹配,再按域名回退
(信源主页是 `https://www.nature.com/` 而出站链接是 `https://www.nature.com/articles/xxx`,
精确匹配不上但属于同一个信源;一个域名下有多个信源时不猜)。

**验证**(真库实跑 12 个 domain 9 的源): `source_links` 2 → **118 条**,
引用图边数 **0 → 22**,被引用最多的信源各 20 次引用。

### 2026-10-31 候选池里 92% 是"别人的文章页"

查「发现→提升」转化率只有 2.2% 的原因,挖出三层:

```
link_diffusion.validate_source 只做可达性验证(URL 格式/HTTP 200/内容类型/标题)
  → 从不跑 QualityValidator → quality_estimate 恒 NULL
    → discoverer 存库时用 discovery_dict.get("quality_score", 0.5) 读 confidence
      → confidence 恒 0.5,而 batch_promote 要求 >= 0.6
        → 6,611 条已验证的候选永远不会被提升
```

**这不是 bug,是缺失的能力,而且门槛在保护我们** —— 这些候选确实没被质量评估过。
但候选池的成分值得看: domain 1 的 6,064 条卡住候选里,大量是
`thepaper.cn/newsDetail_forward_...`、`new.qq.com/rain/a/...`、`informat.cn/qa/...`
这类**别人的文章页**,以及「分享到微博」「发送给QQ好友和群组」这类**社交分享组件**。

**根因是源而不是过滤器**: domain 1 原本的信源池是正义网/检察院/工信厅(泛资讯),
从它们扩散出来的必然是泛资讯。**上一轮清理信源池正是为了这个** ——
domain 1 现在只剩 42 个 active 源(电子发烧友/Red Hat/智能建筑网),
下一轮扩散出来的就会是 IoT/建筑科技内容。

仍然要修的过滤器缺口(纯过滤、零风险):

- 共享黑名单 `backend/app/config/discovery_blacklist.yaml` 补上**中国的社交分享平台**
  (weibo / qzone.qq.com / connect.qq.com / weixin.qq.com / tieba.baidu.com /
  douban.com / renren.com / jyshare.com)与分享组件路径
  (`/widget/` `/qzshare/` `/oneclick/` `/plugin/` `/share.php`)
  → 33 主机名 / 14 路径模式(search_supplement、url_validator、link_diffusion 三处共用)
- `link_diffusion.EXCLUDED_DOMAINS` 同步补上这些社交平台
- 存量清理: 停用 4 个仍 active 的「菜鸟工具」在线工具站源,删除 394 条命中黑名单的候选发现

### 2026-11-01 质量评估接线 + 领域相关性门槛(发现→提升这条链终于通了)

上一节定位到的三层根因,这一轮全部补上,并加了一道新门槛。

**1. `QualityValidator` 读不懂 `URLValidator` 产出的元数据**

`URLValidator` 把有用的信号放在嵌套的 `html_metadata` / `feed_metadata` 里,
而 `QualityValidator` 的打分器只读扁平键(`description`/`author`/`categories`/
`item_count`/...)。**嵌套容器从来没被展开过** → 一个真实网页只暴露出 5~6 个
无意义的字段 → `confidence` 永远卡在 0.3 基准附近 → 0.6 的提升门槛永远够不到。

修法:`QualityValidator.normalize_metadata()` 在打分前展开嵌套容器
(顶层显式键优先);同时 `URLValidator` 补抽 `author`/`categories`/`language`/
`generator` 四个真实信号,feed 补抽 `author`/`categories`/`language`。

**2. `.gov.cn` 域名一直被当成不可信**

`TRUSTED_DOMAINS = {"edu","gov","org"}` 只跟 host 的**最后一段**比,
`www.moj.gov.cn` 的最后一段是 `cn` → 判为不可信(-0.1)。改成后缀集合
(`.gov`/`.gov.cn`/`.edu`/`.edu.cn`/`.org`/`.ac.cn`/`.mil.cn`/`.org.cn`)。

**3. `validate_sources_task` 永远看不到存量候选**

查询条件是 `is_validated IS NOT TRUE`,而**所有策略在创建候选时就把
`is_validated` 置成了 True**(可达即可达,或自动探测到了 RSS)→ 这个任务在生产里
是个死代码。真库实测:**6,832 条候选 validated=True 但 quality_estimate 恒 NULL,
confidence 恒 0.5**,永远卡住。

改成:任务同时捞「没验证过」和「验证过但从没做过质量评估(`quality_estimate IS NULL`)」
两类,并加了 `domain_id` / `limit` 参数(默认每轮 200 条,按 id 从旧到新,
因为每个候选都要发一次 HTTP)。

**4. 新增「领域相关性」门槛(这一轮的关键新增)**

原来只看 `confidence >= 0.6`,而 confidence 回答的是「这个判断有多可信」,
**不是「这个源有多好」,更不是「这个源属于这个领域吗」**。于是泛资讯站能一路畅通 ——
这正是 domain 1 被灌满泛资讯的机制。

新增 `source_discoveries.domain_relevance` 列(迁移 `a5b6c7d8e9f0`,可 downgrade)
+ `app/services/source_discovery/domain_relevance.py`:

```
coverage = 命中关键词权重和 / 全部关键词权重和
peak     = 命中的最高权重 / 最高权重
score    = 0.5 * coverage + 0.5 * peak
```

纯 coverage 太严(实测一个大学 AI 研究页只命中 1 个词 → 0.15,0.3 门槛会把它毙掉),
纯 peak 太松(一个泛用词 "AI" 就能蒙混过关)。ASCII 关键词按词边界匹配
("AI" 不会命中 "AIDS"),多词关键词容忍 `-`/`_` 分隔("Machine Learning" 命中
"machine-learning"),中文关键词按子串匹配。

**提升门槛现在是三道,缺一不可**(常量放在 models 层,
`PROMOTE_MIN_CONFIDENCE/QUALITY/RELEVANCE`,模型方法与 `batch_promote` 共用):

| 门槛 | 含义 | 默认值 |
|---|---|---|
| `confidence >= ` | 这次评估本身可信 | 0.6 |
| `quality_estimate >= ` | 源本身够好(权威/原创/影响力) | 0.55 |
| `domain_relevance >= ` | 源属于这个领域 | 0.3 |

NULL 分数等于「没评估过」,SQL 比较里 NULL 永不成立 → **没评估过的候选不可能被提升**。

**5. 文章页必须挡住(实测现有 395 个活跃源里有 50 个就是文章页)**

`_ARTICLE_URL_PATTERNS` 补了 `/article_`(新浪 SEO 农场
`k.sina.com.cn/article_<id>_<hash>.html`)、`/article/`、`/thread/`、`showforum.php`;
`_is_article_page` 补了「末段是数字 ID」与「末段 ≥25 字符且带连字符(slug)」。
`batch_promote` 提升前再挡一次(创建时的过滤管不到存量候选)。
**例外:候选自带 `rss_url` 时不挡** —— feed 地址按定义就是信源。

回归校验脚本:`backend/scripts/_check_article_filter.py`
(拿 395 个活跃源当基准,被误判的应当是真正的文章页)。

**6. 顺带修掉的翻译层丢字段问题**

`discoverer._create_discovery_from_dict` 只读 `metadata` 键,而
`seed`/`search_supplement` 用的是 `discovery_metadata` → **检索词/排名等溯源信息
全部被静默丢弃**。现在两个键都认(`_extract_discovery_metadata`)。
同时把 `confidence` 与 `quality_estimate` 拆成两个键:
以前只有 `quality_score` 一个键被塞进 confidence 列,于是所有策略产出的候选
都停在 0.5 —— 现在 `confidence` 是置信度,`quality_estimate` 是质量分。

**实测(真库,domain 12 试点)**:

```
搜索: processed=2 new=1        (Baidu 结果几乎全是库里的重复 URL)
验证: total=124 assessed=112 relevant=0   ← 旧公式下相关候选全被 0.3 门槛毙掉
重算(新公式): 6,409/6,833 条相关性 = 0;424 条 > 0
```

**全量回填(真库,6,833 条存量候选)**:

```
按新逻辑跑完: 596 条做了质量评估 / 6,130 条判定跑题(没花一次 HTTP)
              / 159 条链接失效 / 0 条待处理
41 条通过三道数值门槛 → 22 条被文章页/同站点重复/代理端点拦下
→ 提升 11 个新信源(其中 1 个是 API 端点,复核后停用)→ 净增 10
现役信源 395 → 404
```

**「先主题体检再评估质量」是这个顺序的关键**: 一个候选的质量评估要打多次
HTTP(URL 校验含重定向链,最多 6 次请求,每次 10 秒超时)。实测按旧顺序
(先评估质量)回填 6,800 条要 **6 小时以上**(13 分钟才跑完第一批 200 条);
改成先算相关性、明显跑题的直接判不合格后,同样一轮 **20 分钟内跑完** ——
因为 6,130 条候选(90%)相关性为 0,根本不值得为它们发请求。

**新加的拦截规则**(都在 `batch_promote` 提升前生效):

| 规则 | 拦的是什么 | 依据 |
|---|---|---|
| `_is_article_page` 扩充 | 新浪 SEO 农场 `k.sina.com.cn/article_<id>_<hash>.html`、`/article/`、`/abs/`(arXiv)、`/thread/` | 回归校验:拿 395 个活跃源当基准,被误判的确实都是文章页 |
| 末段是数字 ID / 长 slug | `wap.cj.sina.cn/pc/7x24/5180758` 这类条目页 | 同上 |
| `_is_proxy_endpoint` | `bibtexhandler?requtask=upload&url=…` 这类跳转/代理端点 | 实测漏网 1 条,已停用并补规则 |
| 按 host 去重 | 同一个站的多条 URL(`platform.kimi.com` ×3) | `sources.url` 唯一键拦不住 |

**遗留**:`discover_sources_task` 整个发现过程**只用一个事务**,link_diffusion
要在里面跑上万次 HTTP(实测 147 个源用了 36 分钟还没跑完 397 个),
期间 `source_discoveries` 上一直挂着写锁 —— **DDL 迁移会被它无限期挡住**
(本轮 `ALTER TABLE` 就是这么卡了 10 分钟,最后停掉 discovery worker 才落地的)。
按域 `db.commit()` 只在每个域的策略跑完后才发生,粒度太粗。
(`validate_sources_task` 已经改成按 200 条一批提交,不再有这个问题。)

**发现(需要用户决定)**: domain 1「房产科技 PropTech」的关键词表里有
`AI`(权重 0.9),于是**任何 AI 站点都与地产科技领域相关** —— 实测被提升的
新信源里有 Kimi API 开放平台、阿里云百炼 CLI、NVIDIA Blog、AI+Science
(UC Berkeley),这些对 PropTech 只是擦边。要收紧的话,删掉 domain 1 的 `AI`
关键词即可(一行 SQL,`domains.keywords` 是 JSONB)。
六域实测(2026-11-01)补充证据:当天域 1 经搜索新提升 10 个源,明确 PropTech 的
只有智慧建筑评价系统 1 个;bibsonomy API 端点已撤销;机器人新闻网靠「机器人」
关键词(建筑机器人纵向,擦边);其余(NVIDIA Blog、百炼 CLI、Berkeley AI+Science、
新华三、Postman Blog、Kimi 等)全是靠 `AI` 等宽泛关键词放行的泛 AI/ICT 站。

**发现:`search_supplement` 这条搜索路径在当前网络下已经抓不到结果了**(**已解决,见下节「2026-11-01 搜索后端修复」**)
(2026-11-01 实测,探针脚本 `backend/scripts/_probe_baidu_endpoints.py`):

| 入口 | 响应 |
|---|---|
| `www.baidu.com/s` + 桌面 UA | 1,488 字节的「百度安全验证」页,`<h3>` 0 个 |
| `www.baidu.com/s` + 移动 UA | 同上(间歇性:偶发能拿到 2.5MB 正常页) |
| `m.baidu.com/s` | 能拿到完整结果页,但 `data-url` 全是 `m.baidu.com` 内部跳转链接,现有解析器取不到真实 URL |
| 带 cookie jar + Referer | 仍是验证页 |

**这不是解析器 bug** —— 早先那次成功的移动 UA 请求,现有解析器正确解出了
10 条结果。问题是百度对本机返回了验证页,于是**六个领域的关键词搜索加起来
只产出 2 条新候选**(domain 12 → 1 条、domain 20 → 1 条,其余 0 条)。
候选池的新增其实来自 `link_diffusion`(6,428 条),不是搜索。

要恢复搜索能力,得换搜索源(Bing/Sogou/360 的 HTML 端点,或百度开放平台
API 带 key),而不是改解析器。

### 2026-11-01 搜索后端修复:百度 → Bing 主 + 搜狗/360 备(六域实测全链路打通,顺带抓出 promote 真 bug)

**新搜索链路**(`strategies/search_supplement.py` 整体重写,百度路径整条移除):

```
SEARCH_BACKENDS = ("bing", "sogou", "so360")   # 按序尝试,首个非空者胜
```

| 后端 | 端点 | 真实 URL 还原 |
|---|---|---|
| bing(主) | `cn.bing.com/search` | 多数结果直出真实 URL;`bing.com/ck/a?...&u=a1<base64url>` 追踪链接**本地解码**,解不出才发 HTTP |
| sogou | `www.sogou.com/web` | 真实 URL 藏在 `/link?url=` 后:非 302,是 ~220-290 字节 JS/meta 小页,正则提取 `window.location.replace("REAL_URL")` |
| so360 | `www.so.com/s` | 同搜狗(`/link?m=`) |

要点:

- **健康熔断**:网络异常或 SERP 解析 0 条记一次失败,连续 2 次拉黑该后端(实例级,成功清零);单次合法无结果查询不熔断。`backend_health()` 可观测。
- 黑名单/文章页过滤**上移到 `_search_web` 编排层**统一做;后端存活判定只看原始解析产出。
- `_ENGINE_HOST_SUFFIXES` **故意不含 baidu.com**——顺带修掉一个真 bug:`baijiahao.baidu.com` 会被引擎 host 过滤器在解析期静默丢掉、绕过黑名单命中计数。
- DDG(`html.duckduckgo.com`)本网络 ConnectTimeout,不采用;百度验证页是反爬,解析器没问题,**整条移除而非留作末位回退**(留着只会白付每次查询的超时)。

**探针/冒烟证据**(脚本入库 `backend/scripts/_probe_search_backends.py` / `_probe_redirect_resolve.py` / `_probe_redirect_body.py` / `_smoke_search_backend.py` / `_time_search_legs.py`):
Bing 主路径 0.8-0.9s/查询、8-10 条/查询;强制熔断 Bing 后搜狗回退成功还原 sohu/海康/B 站等真实 URL(~4s/查询)。质量门槛:全量 pytest **3635 passed / 1 skipped / 0 failed**(新增约 24 条用例:后端链/解析器/跳转还原/引擎 host 过滤 + rejected-promote 回归),ruff 全绿。

**六域实测「搜索→验证→提升」**(2026-11-01,真库真搜索,入口 `backend/scripts/_discovery_loop.py`;引擎签名取证:270 条新候选 `discovery_metadata->>'backend'='bing'`):

| 域 | 搜索新候选 | 验证 | 提升 |
|---|---|---|---|
| 12 AI热点资讯 | 96+7 | 53 评估 / 57 相关 | **8**(aihub.caict.ac.cn、open.bigmodel.cn、lamda.nju.edu.cn/yehj/ml2026 等) |
| 9 AI企业应用 | 10 | 0——10 条全跑题(8 条企查查类 SEO 污染 + 1 文章页) | 0(正确拒绝) |
| 10 智能家居 | 49 | 23 验证 / 26 相关 | **2**(ThingsCloud、BladeX 物联网平台) |
| 13 科技AI | 15 | 3 验证 / 8 相关 | **1**,但抓出假官网(见下) |
| 1 房产科技 PropTech | 93 | 16 验证 / 17 相关 | **1**(robotnews.com.cn) |
| 20 地产科技化 | 115 | 23 验证 / 23 相关 | **1**(上海市绿色建筑协会 shgbc.org,q=0.64) |

六轮合计:搜索新增 **385 条候选**、提升 **13 个信源**;加上同日更早批次,当天搜索链路共新建 23 个信源,其中 3 个误提升已撤销(bug 见下),现役 +20。

**实测抓出 promote 真 bug:`batch_promote` 不看 `rejection_reason`**。

`mark_rejected` 会把 `is_validated` 置回 True,而质量/相关性分数在拒绝前可能已经写入——没有这道过滤,**被拒行照样满足全部三个数值门槛**。实测 3 条已拒行被提升成信源:

1. **deepseeek.org**(域 13)——三个 e 的 DeepSeek **typosquat 假官网**(标题自称「DeepSeek 下载-深度求索官网」,官方域名是 deepseek.com),其 discovery 上还挂着 `Feed validation failed` 的拒绝记录;
2. `ideas.darden.virginia.edu` 文章页(域 12,`Feed validation failed`);
3. bibsonomy.org API 端点(域 1)——**复核停用之后又被同一查询重提**(`Deactivated after review`)。

修法(`discoverer.batch_promote`):查询补 `rejection_reason.is_(None)`——拒绝是终态,与 validate 的查询口径对齐。附带收益:此前每轮 promote 对同一批「过数值门槛但结构不合格」的存量候选重复拦截 31 条、重复 mark_rejected 的日志噪声随之消失(修后实测 0 条)。回归测试:`test_discovery_quality_wiring.py::test_rejected_candidate_is_not_promoted`。

**数据清理**(全部软操作,可恢复):3 个 source 置 `status='deleted'` + `is_active=false`(id 3531/3534/3550);3 条 discovery 撤销 `is_promoted`、保留原拒绝理由并加撤销备注;`deepseeek.org` 加入 `app/config/discovery_blacklist.yaml`(已验证 `_is_blacklisted` 命中)。

**成本/预算观测**:

- `_build_queries` 给每个关键词生成 6-7 条模板变体:域 1(8 关键词)= 52 条查询 ≈ 12 分钟(含逐条跳转还原/校验 HTTP 与入库);域 20(20 关键词)≈ 140 条查询,超出 `search_daily_limit` 默认 **100/进程** → 查询循环按预算熔断(日志 `Rate limit reached for search API`),单轮只覆盖 ~70% 关键词。要么调大预算,要么给关键词多的域分轮跑——待定。
- `run_search` 的 commit 在整个域的搜索结束后一次性发生:中途被杀 = 该域整轮搜索白跑(域 20 首跑就因后台任务被外部取消丢了全部候选)。分域 commit 粒度仍是遗留问题。
- 结尾的 `asyncpg AsyncEngine.dispose ... attached to a different loop` traceback 是脚本退出时的连接清理噪音,无害(每域日志都有,可忽略)。

- ~~`mypy app/` 仍有约 370 个历史报错~~ **2026-11-06 已全清**(358->0);
  顺手修复类型审查暴露的 4 处真 bug(monitor_tasks suppress TypeError /
  fetch_tasks apparent_encoding AttributeError / gather 漏 CancelledError ×3 /
  keyword_suggester 报错文案 NameError)。
- ~~**相关性算法里硬编码了 8 组 PropTech 语义词**,但对**所有领域**生效~~ **已修(S5, 2026-10-28)**:
  语义分组搬进 `domains.semantic_config`(JSONB,迁移 `e3f4a5b6c7d8`),结构为
  `{"tech_groups": {...}, "news_groups": {...}, "off_topic_groups": {...}}`;
  两个地产 domain(`房产科技 PropTech` / `地产科技化`)回填原词表 → **行为完全等价**
  (等价性探针:changed=0、max|delta|=0.0000);其余 domain 不再被地产词表污染
  (实测变化 ≤0.045,即修复本身)。**还差的一步**:给非地产 domain 各配专属语义分组。
- 信源池 1661 个信源全部标 `active`,但只有 **527** 个被真正抓取过(`last_crawl_at` 非空),
  1,134 个从未抓过;其中 **1,170 个 `consecutive_failures > 0`**。
  ⚠️ 2026-10-31 更正:此前文档里写的"只有 51 个被真正抓取过"是把 `last_fetch_at`
  当成了抓取标志 —— 那一列 1,661 个信源**全都**有值(失败时也会写),
  真正的抓取标志是 `last_crawl_at`,只有 527 个非空。
- `source_links` 表恒为空 —— 出链扩散从未写出链接关系(`link_analyzer` 零调用)。
  `FrequencyEvaluator` 同样零调用,导致 `sources.update_frequency` 恒为 NULL。
  (2026-10-31:networkx 已改为懒加载代理,这 21MB 只在真调用时才付。)
- ~~**playwright 从未初始化成功**~~ **已修(2026-10-31)**:`playwright` pip 包是 1.60.0,
  钉的浏览器修订号是 **1223**,而本机装的是 **1243** —— 版本对不上,每次启动都报
  `Executable doesn't exist`。实测日志里 **初始化成功 0 次 / 失败 7,084 次**
  (最早 2026-10-27 23:57),**1,398/1,661 个 web_scrape 信源一直处于降级状态**
  (退化成纯 HTTP,抓不到 JS 渲染内容,日志清一色 `0 found, status=partial`)。
  修法:`web_worker.init()` 启动失败时回退到本机已存在的 chromium
  (`_find_local_chromium()`,按修订号取最新)—— 实测 playwright 1.60 能正常驱动
  chromium-1243。`python -m playwright install chromium` 也能修,但实测 CDN 只有
  ~1.7MB/分钟,完整装完要 2 小时以上,不可靠。
- 测试跑在 SQLite 上,PostgreSQL 专有行为无覆盖。
- 数据库里残留 4 个历史测试账号(`tester` / `isolation_test_*` / `test_isolation_user` / `final_*`)。
- ~~**应用栈没有守护**~~ **已修(S6, 2026-10-28)**:历史死因 = WSL 发行版空闲自毁(无活动会话时整机关停,
  Redis/docker/所有容器陪葬;过去靠一个僵尸 redis 进程偶然保活,2026-10-28 清理后暴露)。
  现由三层守护:
  1. `scripts/watchdog.py`(`--once` 给计划任务用):体检 5433/6379/8000/3000 + celery PID,谁死拉谁,
     日志 `logs/watchdog.log`;只 start 不 kill,冷却 300s,互斥锁防双实例。
  2. 计划任务 `InfoAggregatorWatchdog`(每 5 分钟)+ `InfoAggregatorWatchdogLogon`(登录时),
     注册脚本 `scripts/register_watchdog_tasks.py`(幂等,`schtasks /Delete` 卸载)。
  3. WSL 侧用**常驻 `wsl.exe -d Ubuntu -e sleep infinity` 客户端会话**保活 ——
     WSL 3.x 只按 **Windows 侧客户端数** 判空闲,发行版内的进程(`[boot] command`
     的 `sleep infinity`)实测**无效**,发行版仍会整个 Stopped。
     **2026-10-29 起这条已与本栈无关**:Redis 迁到 Memurai 后,栈不再依赖 WSL;
     keeper 保留只是为了别让同一发行版里的第三方容器被空闲拆除。
  长期停机需先 `schtasks /Change /TN InfoAggregatorWatchdog /DISABLE`(stop_all.py 结尾有同样提示);
  坏死的旧开机任务 `InfoAgg-All`(VBS 里 WSL 路径乱码 + 指向已删除的 start-all.sh)已禁用。
  **PostgreSQL 也归看门狗管**:它是整个栈的根基,历史上每天被干净地
  `shutdown immediate` 一次(见 `F:\Program Files\PostgreSQL\16\data\log\*.log`)
  而无人拉起;看门狗现在检查 5433 并 `Start-Service`,
  服务本身也配了失败恢复(`sc failure ... actions= restart/60000/restart/60000/restart/300000`)。
  **celery 重复实例防护**:`_celery_guard` 改为全量进程清点(父子合并、按创建时间排序、
  保留最新杀重复)—— 此前 PID 文件机制会累积出 5 个 beat,同一定时任务被触发 5 次
  (等于重复抓取 + 重复 LLM 计费)。
  **2026-10-29 修掉看门狗自己的三个静默失效**(都是"看门狗在,但什么也没做"):
  - **计划任务被系统设置停掉**:`schtasks /SC` 生成的默认设置里
    `DisallowStartIfOnBatteries`/`StopIfGoingOnBatteries`/`StopOnIdleEnd` 全是 ON。
    本机**经常在电池上**(实测 `BatteryStatus=1`),且一空闲就满足条件 —— 2026-10-29
    实测看门狗在 22:23 之后再没跑过,日志最后一行停在 `=== watchdog pass start ===`。
    现在改用 XML 注册(`register_watchdog_tasks.py`),三项全关,并加
    `RunLevel=HighestAvailable`(要 `Start-Service` 控制服务)+ `ExecutionTimeLimit=PT10M`。
  - **单轮卡死就再也不会有下一轮**:WMI/PowerShell 调用挂起时,计划任务报
    "已有实例在运行"并跳过之后每一轮。现在单轮有 240s 硬时限,超时即自杀
    (锁变成死 PID,下一轮由 `acquire_lock` 接管);并且每项检查单独隔离,
    一个坏探针不再饿死其它组件。
  - **进程快照解码崩溃**:`_celery_guard.process_snapshot` 用 `text=True` 走默认
    cp936 解码,遇到非 GBK 的命令行字节就 `UnicodeDecodeError`(在 subprocess 的
    reader 线程里),stdout 被截断 → **所有 celery 角色都被判成"没在跑"**。
    现在 PowerShell 强制 UTF-8 输出 + 字节级 `errors="replace"` 解码。
- `backend/tests/e2e/test_b1.py`、`test_b4.py`、`test_b7.py` 各自抄了一份
  engine/session/client 夹具(~408 行重复),且 b1 与 b4 有 5 个同名同实现的测试。
  夹具上提需要按 scope 分叉(b4 要 function 级、b1/b7 要 session 级),留作后续。
- **LLM 日榜天生不稳定**:`temperature=0` 仍有 3/10 篇波动,排名会随重跑互换。
  若要稳定榜单,需把 LLM 输出固定(录制回放)或改用确定性评分。
- ~~**「每日 Top20」在数据层没有日期维度**~~ **已修(S8+S7, 2026-10-28)**:
  新增 `articles.score_date`(Date)+ `articles.p2_relevance_score`(Float),
  迁移 `c1d2e3f4a5b6`(回填 + 历史去重)。现在:
  - `score_stage1` 给文章盖 `score_date = target_date.date()`;
  - `generate_top20_task` **清除该 domain 全部旧标记**(不再只清 fetched_at 当天),
    评选条件改为 `score_date == 目标日` → **不再跨天叠加**;
  - `list_articles(is_top20=)` 真读 `is_top20` 列(原来恒套 percentile 95..100、
    且忽略参数值);`score_date` 过滤改读 `score_date` 列;
  - `/articles/top20` 与 `/articles/top20/{domain_id}` 都改读 `is_top20` 标记
    (原来现算 `ORDER BY final_rank_score DESC LIMIT 20`)→ 用户看到的与任务算出的
    终于是同一个东西;
  - `daily_rank` 现在有读取点(两个 top20 端点按它排序)。
  - 真库实测:迁移前 195 篇 `is_top20`(domain 9 占 84 篇、rank 重复 4–5 次)→
    迁移后 **62 篇**,每 domain 仅 1 个评分日,`(domain, score_date, daily_rank)`
    重复数 **0**。
  - 顺带修了 `ScoreAggregator` 的 `or` 假值 bug:`a or b` 让真实的 `0.0` 分数被
    静默升级成 0.5 默认值(阶段一/阶段二都受影响),改为「取第一个非 None」。
  详见 `docs/CAPABILITY-MATRIX.md` §2.1.1。
- ~~**死列清理(S2)**~~ **已做,但只删了能被证明无人用的 5 列**(迁移 `d2e3f4a5b6c7`):
  `fetch_tasks.backoff_seconds`、`scoring_feedback.corrected_timeliness_score` /
  `corrected_importance_score` / `corrected_citation_score` / `is_incorporated`。
  机械重算的完整分档见 `docs/CAPABILITY-MATRIX.md` §2.1.2:
  **档 B = 120 个列被 schema/router/service/task 引用**(如 `articles.p2_reference_count`、
  `sources.update_frequency`),删它们要连带改线格式 → 留给下一轮;
  `source_links` 整表 0 行(`link_analyzer` 零调用)但 `target_url` 是 NOT NULL 核心列
  → 整表列入下一轮,没在这轮拆。
- **S1 已做**:`rss_directory` 与 `seed` 两个发现策略**冻结**(移出 `DEFAULT_STRATEGIES`,
  代码保留、显式调用仍可跑)。证据:生产库 `source_discoveries.discovery_method` 只有
  `link_diffusion`(5101)/`web_crawl`(1689)/`search_supplement`(258)/`manual`(3),
  这两个从未产出过一行。

### 2026-11-02 房地产政策域(「及时了解各地房地产新政」)

**需求**:新增一个专门收集全国各地房地产政策的模块,核心是"**及时**了解各地**新政**"。

**形态决策:不建独立子系统,在现有管道内建「房地产政策」域 + 抓取时效改造。**
平台已有 domain→discover→fetch→score→Top20 全链,政策域接入即得"今日新政 Top20",
前端零改动(新域自动出现在现有 domains 页)。政策结构化字段(发布机构/地区/文号/类型)
留 Phase 2。

#### 1) 抓取时效:信源级 `fetch_interval_minutes` 可空覆盖列

调度器的节奏原先**硬编码在策略上**(RSS 每小时 / web_scrape 每天一次,
`fetch_tasks.py::_schedule_fetch_async`)。对政策源太慢 —— 地方住建局随时可能发新政,
"一天看一次"意味着最多迟到 24 小时。

- 新增列 `sources.fetch_interval_minutes` (Integer, nullable) + 迁移 `b7c8d9e0f1a2`
- `NULL` = 沿用策略默认(rss 60 分钟 / 其他 1440 分钟),**1640 个存量源行为不变**
- 非空 = 该源按覆盖值到期(政策源设 60 分钟)
- 精确判定在 Python 侧 `_source_fetch_due`(aware/naive 统一用 `_as_naive_utc`),
  SQL WHERE 只做**粗超集**(全库最小覆盖值),避免方言差异(测试跑 SQLite)

#### 2) Top20 高频刷新(fast-track)

beat 的 Top20 生成只有**每天 01:00** 一次(`generate-top20-daily`)。新政即使当天抓进来,
榜单也要等第二天才重排 —— 对"及时"是硬伤。

- 新增 `settings.top20_fast_track_domain_ids`(逗号分隔域 ID)+ `top20_fast_track_interval_minutes`(默认 30)
- 新增任务 `refresh_fast_track_top20_task`:对名单内的域**先聚合再重排**
  (同一个协程里顺序执行,不拆成两条消息 —— 多 worker 下会乱序)
- 未配置时任务直接空转,其余 6 个域行为一个字都不变

#### 3) 聚合口径:fast-track 下纳入"只有阶段一"的文章

**关键发现**:`_aggregate_scores_async` 的候选条件要求 `p2_raw_score IS NOT NULL`,
而 Top20 的入选条件是 `final_rank_score IS NOT NULL` —— 于是
"当天刚抓到的政策文章"必须等阶段二(LLM,每 2 小时 + 每日配额 200)跑完才可能进榜。
时效敏感域等不起。

- `_aggregate_scores_async(..., include_stage1_only=False)` 新增可选参数,
  **默认 False = 历史行为不变**;fast-track 传 True
- fast-track 下 p2 缺失时 final 用 **p1 代替 0.5 兜底**(不是常数 0.5 ——
  常数会把所有这类文章压到同一水平 0.35,排序几乎随机)

#### 4) 词表与语义配置:primary/secondary 分组,**刻意不含城市名**

```
primary (1.5): 房地产政策/楼市新政/住房政策/限购/限售/限贷/首付比例/房贷利率/
                公积金政策/购房补贴/住房保障/保障性租赁住房/收储/以旧换新
secondary (1.0): 城市更新/老旧小区改造/土地供应/容积率/契税/租购并举/
                商品房销售制度/购房资格/住宅专项维修资金/房地产税
```

城市名**不放进词表** —— 域 1 的教训:泛词(如 "AI")会把泛 AI 站点放行;城市名(如 "上海")
会让"提到上海的普通新闻"也算相关。城市维度由**信源**(各市住建局栏目页)承载。

> **域 1 的 "AI" 已经删了(2026-11-04)** —— 泛词的代价实测:域 1 曾有 32 个
> 名字/URL 含 ai 的信源(NVIDIA Blog、langchain-ai、Berkeley AI Research、
> 阿里云百炼 CLI…)、1157 篇文章里 217 篇(18.7%)标题摘要含 ai。改法是删
> "AI"(0.9)换成更精确的 **AIOT / 智慧工地 / 智能建造**,并停用那 6 个纯 AI 源、
> 软删它们已入库的 15 篇文章。词表里剩下的"智能家居/机器人/物联网/智慧建筑"
> 才是这个域真正要的东西。

**改词表必须重建域中心向量** —— `generate_domain_center_embedding` 是用
「域名 + 描述 + **关键词名**」拼文本生成向量的(权重不参与),而且**向量已存在
就直接跳过**。所以改完 `domains.keywords` 必须先 `UPDATE domains SET
embedding = NULL` 再跑生成任务,否则余弦相关性还是按老中心算。
`backend/scripts/_rebuild_domain1_center.py` 是现成的做法。

`semantic_config` 三部分(政策域专用,其他域不受影响):
- `tech_groups` 5 组(调控工具/供给侧/改造更新/交易与信贷/行业治理)—— 命中越多相关性越高
- `off_topic_groups` 7 组(时政党建/证券行情/军事外交 + 人事资质/非房建标准/会议活动/民生服务)—— 命中扣分
- `scoring_weights` `{relevance 0.4, timeliness 0.4, importance 0.2}` —— **域级权重覆盖**
- `required_groups` 白名单(公文文种)—— 命中任意一组才入选,**只看标题**
- `top20_max_age_days` 90 —— 域级时效闸门

#### 5) 修掉的五个真缺陷(都在生产抓取链路上)

探针/实跑暴露的,不是配置问题而是代码问题:

| 缺陷 | 现象 | 根因 | 修法 |
|---|---|---|---|
| **主内容容器选错** | 南京住建局 found=0(全页扫描有 15 条) | `_pick_main_container` 命中了 `<input class="seah-con">` —— 一个输入框 | 容器标签白名单 + **容器内无文章链接时回退全页** |
| **URL 形态不认识** | 北京住建委 found=0(56 篇文章一条都不认) | `ARTICLE_PATTERNS` 全是英文站模式 | 补中文政府站形态:`/art/`、`content_N`、`post_N`、`/20NNNN/`、`t20NNNN`、**末段 `index.shtml` + 上一段数字 ID** |
| **发布日期全空** | 280 篇文章 `published_at` 100% 为 NULL | 政府站把日期放在**列表页**,正文页没有 `article:published_time` meta | 列表页取链接时**顺手取日期**(`app/services/content_fetcher/date_hints.py`),正文页能提取到时仍优先用它 |
| **`use_playwright` 是死开关** | 天津-房地产公示 found=0(返回的是 "Please enable JavaScript" 质询页) | 开关读的是 `source.metadata` —— 那是 SQLAlchemy declarative 的**类级 `MetaData` 对象,没有 `.get()`**,一调用就 AttributeError | 改读 `discovery_metadata.use_playwright`;生产的 `fetch()` 也尊重该开关 |
| **栏目页混进文章** | 政策域 Top20 里 20 篇有 8 篇是"法律声明""欢迎访问…网站""2026年" | 政府站列表页混着栏目/页脚/首页链接 | 抓取侧加链接文本过滤(`_is_junk_link_text`);历史数据用标题整体匹配清理 |

第三条的连带影响:时效性评分与"今日新政"排序都依赖发布时间,日期全空等于两个功能都瞎。

#### 6) 两个坑(都是实测踩出来的,写下来防重蹈)

**A. 探针必须用生产同款解析器。**
本轮最大的坑:探针脚本用 `html_fetcher.HTMLFetcher`,而**生产抓取走
`workers/web_worker.py`**(`HTMLFetcher` 只服务 legacy fallback 链路)。
结果是探针报"20/20 可用",实跑却有源 found=0 —— 两套解析逻辑根本不是一套。
修完 web_worker 后南京 0→15、北京 0→56。

> **教训**:验证"这个源能不能抓"必须用生产代码路径,不能另写一套探针解析器。

**B. 删库不等于清去重缓存。**
四层去重的 URL 层与内容哈希层走 Redis(`dedup:url:*` / `dedup:content:*`,TTL 7 天)。
删掉某个域的文章再重抓时,同一批 URL 会被缓存判成重复,新增数恒为 0
(实测北京住建委 found=56 但 added=0)。必须一并清 `dedup:*` 键。

**C. 别把 Python bool 混进 SQLAlchemy 的 `and_()`。**
`and_(False, ...)` 会渲染成 `0 = 1`,而它在 SQLite 里与 OR 组合时**整个条件求值为真**
(实测:`p2_raw_score IS NOT NULL` 为 0 的行仍然命中)。改成显式 if/else 分支构造条件。

#### 7) 种子信源:21 个(现活跃 18),全部经探针 + 真实抓取验证

部委级 4 + 一线 7 + 其他重点城市 7 + 媒体 3。脚本入库:
`backend/scripts/_seed_policy_domain.py`(幂等)。

**2026-11-04 扩城**:新增 6 个可用源(杭州×2、武汉×2、苏州、西安、南京),
覆盖城市从 6 个增加到 **10 个**(京沪穗津渝深杭汉苏西宁)。新增源全部走
"探针 → 真实抓取"两步验证,详见「政策域扩城」一节。同日再补**省级住建厅
渠道**(四川×2、河南×2)覆盖成都/郑州 —— 市级渠道被 WAF/robots 挡住,
省级文件同样约束本地市场。覆盖城市最终 **13 个**。

**三个源被移除**:
- **中国人民银行**:robots.txt 禁止抓取(`can_fetch=False`)。**遵守 robots,不绕过** →
  软删除(`status='deleted'` + `is_active=false`)。
- **证券时报 / 每日经济新闻**:用**首页**当源,抓到 116+14 篇全是股市/财经新闻
  (证券时报还一条日期都取不到 —— 首页新闻流的日期不在链接旁边)。噪音远大于价值,
  Phase 2 换成中房网/克而瑞这类地产垂直频道的栏目页。
- **成都住建局两个栏目 / 郑州 public 站**(2026-11-04):成都被 WAF `412` 挡,
  郑州 `public.zhengzhou.gov.cn` 的 robots 是 `Disallow: /`。**不绕过 robots** →
  停用并记 `discovery_metadata.disabled_reason`,改走省级住建厅。

#### 8) 实测结果(真库,2026-11-02)

- 19/19 源全部抓出文章(修复前 0/19);一轮新增 301 篇;清理噪音后有效 **163 篇**
- `published_at` 覆盖:政府站 31/36、34/36、23/27、16/18、7/7、6/6、5/5、4/4、3/3(近 100%);
  媒体首页源 0%(已移除)
- Top20 出榜 20 篇,前列为真政策:
  「上海优化房地产政策措施 精准施策促进合理购房需求积极释放」、
  「北京市住建委等4部门关于发布本市贯彻落实《关于完善商品住房销售制度的通知》」、
  「北京市住建委 市监局关于发布《北京市商品房预售合同（示范文本）》」、
  「天津市住建委关于印发《天津市新建商品房预售资金监管办法》的通知」、
  「北京市房地产经纪机构、住房租赁企业备案管理暂行办法」、
  「广州市保障性租赁住房管理办法（暂行）」、
  「安家金陵 惠享金秋｜南京多措并举支持住房消费」

#### 9) 顺手修掉的平台级缺陷:列表端点不过滤 `is_deleted`

用户在内容流里看到一条标题为「2026年」的条目(来源:北京市住建委-政策文件,
带 0.52 分和 Top20 标签)。查库发现:

```
id=11586  is_deleted=True  top20=False  final_rank_score=0.5234
```

**它早就被软删除了 —— 是接口把它显示出来的。**

根因:`articles.is_deleted` 是既有的"不展示"标记,但**所有文章列表端点从来没
读过它** —— 只过滤了 `hidden_by_feedback`(2026-10-27 那轮补的)。于是任何被
软删除的文章都会继续出现在内容流 / Top20 / 日报 / 搜索里。

- 新增 `app/core/authz.py::not_deleted_articles()`,在 **12 处列表端点**补上
  (articles 6 / content 4 / quality 2)。单篇详情端点**不**加 —— 已删文章仍可
  按 id 打开,便于追溯。
- 同时清掉软删除文章身上的 p1/p2/final 分数:它们不参与评分(评分链路本来就
  过滤 `is_deleted`),但留着会让人误以为这条内容被评估过。
- 重算脚本 `_rescore_policy_domain.py` 的 RESET_SQL 也补了 `is_deleted = false`
  —— 此前重算会把已删文章一起算一遍,让它们的分数虚高。

> **教训**:软删除在别的链路(评分、embedding、监控)是**被尊重**的,唯独列表端点
> 漏了。清理噪音用软删除时,这个缺口会立刻暴露成"删了还在页面上"。

#### 10) 已知限制(Phase 2)

- **媒体源需要换成地产垂直频道**:现在没有媒体源,政策解读类内容只靠政府站自有解读栏目。
- **政策结构化字段缺失**:发布机构/地区/文号/政策类型/生效日期还没抽取,只能靠标题判断。
- **日期覆盖率不是 100%**:少数列表页的日期不在链接旁边(如"2026年"这种年份标签)。
- **"今日"口径**:`score_date` 是**评分日**(抓到的当天),不是政策发布日 ——
  一份上周发布、本周才被政策栏目收录的新政,会出现在本周的榜单里。
- **抓取队列有积压**(实测 `skipped_already_queued=273`):政策源虽然 60 分钟就到期,
  但要排在队列里等。调度器按 `last_fetch_at` 升序取源(最久没抓的优先),
  政策源通常排在前面,但极端情况下仍可能延迟。
- **`.env` 必须纯 ASCII**:starlette 用平台默认编码(cp936)读 `.env`,中文注释会
  直接让后端起不来。见「编码陷阱」第 2 条。
- **榜单里仍有"政策周边"内容**:住建部的**行业标准征求意见**、房企**资质公示**、
  部门**培训会**也在榜上 —— 它们是政策相关但不是"楼市新政"。相关性词表覆盖不到
  这类措辞,Phase 2 可以把词表扩到"标准/公示/办法/通知"等文种。

### 2026-11-02 内容流缺日期 + 非中文文章自动翻译

用户反馈两条：**① 内容流每篇文章没有日期 ② 非中文文章要自动翻译为中文**。

#### 1) 缺日期的真实规模:不是政策域的问题,是全平台的老问题

| 抓取策略 | 文章数 | 缺 published_at | 占比 |
|---|---|---|---|
| rss | 1401 | 1 | **0.1%** |
| web_scrape | 7014 | 5448 | **77.7%** |

**RSS 几乎不缺,网页抓取缺 78%** —— 差别在提取逻辑:
`article_parser` 只认 `article:published_time` 一个 meta(严格相等),外加
JSON-LD 里 `@type == "NewsArticle"` 才认 `datePublished`。政府站/媒体站五花八门:

```html
<meta name="pubdate" content="2026-10-29">   <!-- 大小写混用 -->
<meta name="DC.date" content="2026-10-29">
<meta property="og:published_time" content="...">
<time datetime="2026-10-29">...</time>
<h1>标题</h1><div class="info">2026-10-29 来源:xx局</div>  <!-- 最常见 -->
```

**修法**(`app/services/content_fetcher/parsers/article_parser.py`):
- meta 名字扩到 15 个(pubdate / publishdate / DC.date / og:published_time /
  sailthru.date / citation_publication_date …),比较时统一小写
- JSON-LD 放宽:`@type` 含 Article 即可,不再只认 NewsArticle
- 新增 `<time datetime>` 元素
- 新增**标题就近**兜底(`date_hints.find_date_near_title`):日期常在标题下方
  那一行,meta 和 JSON-LD 都没有时只有这条路
- 日期统一归一为 **naive UTC** —— 列是 TIMESTAMP WITHOUT TIME ZONE,而页面日期
  常带时区,直接写会报 "can't subtract offset-naive and offset-aware"

实测:抽 12 篇重抓,修复后的提取逻辑 **12/12 全部命中**(少数派、中国政府网英文版、
RedHat —— 这些之前全都没有日期)。

#### 2) 历史补齐:两个互补手段

**列表页批量回填**(`backend/scripts/_backfill_published_dates.py`):
一个源抓一次列表页 → 从"标题 + 日期 + 链接"里按 **URL 精确匹配**回填该源
所有文章的日期(URL 是主键,零歧义)。

> 踩坑:第一版用"链接旁边找日期"(只看祖先容器),命中率 **0** —— 表格排版里
> 日期在**兄弟节点**(`<td><a>标题</a></td><td>日期</td>`),不在祖先容器里。
> 改成**按文档顺序**把链接与日期节点排成序列、给每个日期配"它前面最近的链接"
> 才有命中(前瞻眼 23/111)。

**正文页重抓回填**(`backfill_published_dates_task`,beat 每小时 :20 跑 100 篇):
重抓一次正文页、只取日期写回。**不用重跑抓取** —— 重跑会重新入库、重新评分、
重新生成 embedding,代价远大于"补一个日期"。

#### 3) 接口层回退:让每篇文章立刻都有时间

`app/api/routers/_display.py::display_published_at`:
`published_at` 缺失时回退到 `fetched_at`(收录时间),并打 `published_at_estimated` 标记。

**语义要诚实**:回退值是**收录时间**不是发布时间,前端显示成"收录于 4 天前"
而不是冒充发布日期 —— 否则一篇 2024 年的旧文今天才被抓到,会显示成"今天"。
前端 title 属性里也标注了"源站未标注发布日期,此处为平台收录时间"。

#### 4) 自动翻译:只翻标题 + 摘要

| 项 | 决定 | 理由 |
|---|---|---|
| 范围 | 标题 + 摘要 | 内容流显示的就是这两样;正文动辄几千 token,1574 篇全翻既慢又贵 |
| 判定 | 标题无中文字符 | 标题是最直接的语言信号(正文里夹个中文标点就误判) |
| 存储 | 新增 `title_zh` / `excerpt_zh` | **不覆盖原文** —— 原文要留着追溯、也要能换模型重译 |
| 时机 | 独立 celery 任务(beat 每小时 :40) | 不阻塞抓取主链路 |
| 配额 | 独立 `translation_daily_limit`(默认 500/天) | 翻译走同一个 LLM,但不能把评分的日配额吃光 —— 评分是功能链一环,翻译是增强 |

规模:实测全库 1514 篇 `language=en`、1574 篇标题非中文(18.7%);最近 7 天新增
8170 篇里有 1471 篇非中文(每天约 200 篇增量)。
成本估算:每篇约 900 token,1574 篇全量约 ¥2-3 —— 所以配额给到 500/天是合理的
(3 天翻完存量)。

`LLMClient` 基类新增通用 `chat()`(三家客户端只差 API_URL 和默认模型,所以放基类
一次实现),翻译服务复用它。

> **踩坑:光靠 `title_zh IS NULL` 扫描,中文文章会永远挡在队列前面。**
> 中文文章不需要翻译,`title_zh` 就一直是 NULL,于是每次扫描都把它们取回来
> 又丢掉 —— 早期几千篇中文文章把后面的英文文章全堵死了,实测一次运行直接报
> `Nothing to translate`,而当时还有 1500+ 篇英文文章没翻。
> 修法:新增 `articles.translation_checked` 列(migration `d9e0f1a2b3c4`)——
> **每篇只被"决定"一次**:翻好的置 `title_zh` + `checked=true`,确认是中文的置
> `checked=true` 且 `title_zh` 留空。扫描队列才真正变成工作队列。
> 顺带把扫描范围放大到 `limit*10`(确认中文只要一次 UPDATE,翻译要一次 LLM 调用)。

**搜索也要搜译文**:内容流显示的是译文,用户按中文找就必须搜得到 ——
`/content/search` 与 `/articles/search` 的查询条件都加了 `title_zh` / `excerpt_zh`。
前端在译文下方显示"原文: …"(`title_original`)。

实测:"Sam Altman is ready to decelerate" → "Sam Altman 准备放慢脚步";
"How AI Will Change Chip Design" → "AI将如何改变芯片设计",
摘要与发布日期(2022-02-08,真实发布日期非收录时间)都正确 ✓
