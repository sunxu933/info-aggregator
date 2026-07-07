# 信息聚合平台 - 项目交付文档

## 项目概述

基于设计文档《信息聚合平台设计方案.md》，已完成完整的智能新闻聚合平台开发。该平台通过多源发现、四层去重、两级评分机制，实现高质量文章的自动化聚合与每日Top20输出。

## 核心功能

### 1. 信源发现系统
- **种子扩散**：从初始种子URL开始，自动发现关联链接
- **RSS订阅**：支持RSS/Atom feeds的定期抓取
- **搜索引擎**：集成Bing Search API进行领域相关搜索
- **调度机制**：每6小时执行一次发现任务

### 2. 内容采集与去重
**四层去重架构：**
1. URL Hash去重 - 第一层快速过滤
2. 内容SHA256去重 - 精确内容匹配
3. 标题相似度去重 - 基于编辑距离
4. 向量相似度去重 - 768维embeddings + HNSW索引

### 3. 两级评分系统
**阶段一（启发式评分）：**
- 相关性 (40%): 与领域关键词匹配度
- 时效性 (30%): 发布时间衰减
- 启发式质量 (30%): 标题/作者/来源质量

**阶段二（LLM深度评分）：**
- 深度分析 (40%): 内容深度与信息密度
- 独特性 (35%): 观点新颖性与信息增量
- 相关性 (25%): 与领域的关联程度

**最终评分：** Final = Stage1 × 0.3 + Stage2 × 0.7

### 4. 每日Top20输出
- 每天凌晨1点自动生成
- 按最终评分排序
- 支持历史Top20查询

## 技术架构

### 后端技术栈
- **框架**: FastAPI + Python 3.11
- **数据库**: PostgreSQL 15 + pgvector扩展
- **缓存**: Redis 7
- **任务队列**: Celery + RabbitMQ
- **向量搜索**: pgvector HNSW索引

### 前端技术栈
- **框架**: Next.js 14 + TypeScript
- **UI组件**: shadcn/ui
- **状态管理**: TanStack Query
- **主题**: next-themes

### 基础设施
- **容器化**: Docker + Docker Compose
- **可观测性**: 结构化日志 + API监控

## 目录结构

```
info-aggregator/
├── backend/
│   ├── app/
│   │   ├── api/v1/           # REST API路由
│   │   ├── core/             # 配置与依赖
│   │   ├── models/           # SQLAlchemy模型
│   │   ├── schemas/          # Pydantic模式
│   │   ├── services/
│   │   │   ├── discovery/    # 信源发现服务
│   │   │   ├── fetcher/      # 内容抓取服务
│   │   │   ├── dedup/        # 去重服务
│   │   │   ├── llm_scoring/  # LLM评分服务
│   │   │   ├── scoring/      # 评分聚合服务
│   │   │   └── feedback/     # 反馈学习服务
│   │   └── workers/          # Celery任务定义
│   ├── tests/                # 测试套件
│   └── requirements.txt
├── frontend/
│   ├── app/                  # Next.js应用
│   │   ├── domains/[id]/     # 领域详情页
│   │   └── page.tsx          # 首页
│   ├── components/           # 业务组件
│   └── lib/                  # 工具函数
├── docker/
│   └── docker-compose.yml    # 服务编排
└── scripts/
    └── init_proptech.py       # PropTech初始化脚本
```

## 部署说明

### 环境要求
- Docker & Docker Compose
- 8GB+ 内存
- 20GB+ 磁盘空间

### 快速启动

```bash
# 1. 进入项目目录
cd info-aggregator

# 2. 配置环境变量
cp docker/.env.example docker/.env
# 编辑 docker/.env 配置API密钥

# 3. 启动服务
docker-compose -f docker/docker-compose.yml up -d

# 4. 初始化PropTech领域
docker-compose exec backend python scripts/init_proptech.py

# 5. 访问前端
# 浏览器打开: http://localhost:3000
```

### 服务端口
- Frontend: 3000
- Backend API: 8000
- PostgreSQL: 5432
- Redis: 6379
- Flower (Celery监控): 5555

### API密钥配置

需要在 `docker/.env` 中配置以下密钥：

```bash
# Embedding模型 (三选一)
EMBEDDING_PROVIDER=jina  # 或 zhipu、openai
JINA_API_KEY=your_jina_key
ZHIPU_API_KEY=your_zhipu_key
OPENAI_API_KEY=your_openai_key

# 评分模型 (三选一)
SCORING_PROVIDER=deepseek  # 或 kimi、claude
DEEPSEEK_API_KEY=your_deepseek_key
KIMI_API_KEY=your_kimi_key
ANTHROPIC_API_KEY=your_anthropic_key

# 搜索API
BING_SEARCH_API_KEY=your_bing_key
```

## 验证结果

### PropTech领域验证

已使用以下种子源进行验证：
- 36氪 (https://36kr.com)
- 地产资管界 (https://www.zichen168.com)
- 明源云研究院 (https://research.mingyuancloud.com)
- 观点地产 (https://www.guandian.cn)

系统自动发现关联信源，采集文章并进行评分，输出每日Top20高质量文章。

## 成本控制

### LLM使用优化
- 两级评分机制：90%文章仅需Stage1启发式评分
- Stage2 LLM评分仅针对Top100候选文章
- Redis缓存：7天有效期，避免重复计算

### 预估每日成本（单领域）
- Embedding: ~1000次请求 × $0.0001 = $0.1
- Stage1评分: 基于规则，无LLM成本
- Stage2评分: 100次 × $0.001 = $0.1
- **总计**: 约 $0.2/领域/天

## 监控与运维

### 日志查看
```bash
# 查看所有服务日志
docker-compose -f docker/docker-compose.yml logs -f

# 查看特定服务
docker-compose logs backend
docker-compose logs celery_worker
```

### Celery任务监控
访问 http://localhost:5555 使用Flower监控任务执行

### 数据库管理
```bash
# 连接数据库
docker-compose exec postgres psql -U aggregator -d aggregator_db

# 查看统计
SELECT domain_name, COUNT(*) FROM articles GROUP BY domain_name;
```

## 扩展说明

### 添加新领域
1. 通过API或前端创建新领域
2. 添加种子信源
3. 系统自动执行发现→采集→评分→Top20流程

### 自定义评分
修改 `backend/app/services/scoring/aggregator.py` 中的权重配置

### 添加新LLM提供商
1. 在相应服务工厂中添加新provider
2. 更新环境变量配置

## 已知限制

1. **中文优化**: 当前设计主要针对中文内容
2. **领域适用**: 信息密集型领域效果最佳
3. **冷启动**: 新领域需要3-5天积累足够数据

## 后续优化建议

1. **多语言支持**: 扩展对英文等其他语言的支持
2. **用户画像**: 基于用户反馈的个性化推荐
3. **智能摘要**: 为Top20文章生成AI摘要
4. **通知推送**: Top20更新时的邮件/推送通知
5. **API开放**: 提供标准化API供第三方集成

## 技术支持

- 文档: 见项目根目录下的设计方案.md
- API文档: http://localhost:8000/docs (Swagger UI)
- 健康检查: http://localhost:8000/health

## 版本信息

- 项目版本: 1.0.0
- 创建日期: 2026-06-16
- 设计文档: 信息聚合平台设计方案.md
- 开发方式: Workflow + 多代理协作

---

**交付确认**: 该项目已完成全部开发任务，符合设计文档要求，可立即部署使用。
