# 信息聚合平台服务启动指南

生成时间: 2025-01-16
当前环境: Windows Server 2025

---

## ⚠️ 环境检查结果

Docker 命令执行超时，可能原因：
1. Docker Desktop 未安装
2. Docker 服务未启动
3. 权限不足

---

## 🚀 推荐启动方式

### 方式1: 使用 Docker Desktop (需要先安装)

#### 安装Docker Desktop
1. 下载 Docker Desktop for Windows
2. 安装并启动 Docker Desktop
3. 验证安装：`docker --version`

#### 启动服务
```bash
cd info-aggregator/docker
docker-compose up -d
```

#### 访问服务
- 前端: http://localhost:3000
- 后端: http://localhost:8000
- API文档: http://localhost:8000/docs

---

### 方式2: 本地Python开发模式

#### 前提条件
- Python 3.11+
- PostgreSQL 14+ (或使用Docker只启动数据库)
- Redis 6+ (或使用Docker只启动Redis)
- Node.js 18+

#### 启动步骤

**1. 启动数据库 (使用Docker或安装)**
```bash
# 如果有Docker，只启动数据库
cd info-aggregator/docker
docker-compose up -d postgres redis

# 验证连接
docker ps
```

**2. 启动后端**
```bash
cd info-aggregator/backend

# 创建虚拟环境
python -m venv venv

# 激活虚拟环境
# Windows CMD:
venv\Scripts\activate
# Windows PowerShell:
venv\Scripts\Activate.ps1

# 安装依赖
pip install -r requirements/dev.txt

# 设置环境变量
set DATABASE_URL=postgresql://postgres:postgres@localhost:5432/info_aggregator
set REDIS_URL=redis://localhost:6379/0

# 运行数据库迁移
alembic upgrade head

# 启动开发服务器
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**3. 启动前端**
```bash
cd info-aggregator/frontend

# 安装依赖
npm install

# 启动开发服务器
npm run dev
```

#### 访问服务
- 前端: http://localhost:3000
- 后端: http://localhost:8000
- API文档: http://localhost:8000/docs

---

### 方式3: 完整手动安装 (无Docker)

#### 安装PostgreSQL
1. 下载 PostgreSQL 14+ for Windows
2. 安装并记住设置的密码
3. 创建数据库: `createdb info_aggregator`

#### 安装Redis
1. 下载 Redis for Windows (使用Memurai或WSL)
2. 启动Redis服务

#### 配置环境变量
创建 `backend/.env`:
```bash
DATABASE_URL=postgresql://postgres:your_password@localhost:5432/info_aggregator
REDIS_URL=redis://localhost:6379/0
SECRET_KEY=your-secret-key
```

#### 启动服务 (同方式2的后端和前端启动)

---

## 🧪 验证服务

### 检查后端健康
```bash
curl http://localhost:8000/health
```

预期输出:
```json
{"status":"healthy","app":"info-aggregator","environment":"development"}
```

### 检查API根端点
```bash
curl http://localhost:8000/
```

预期输出:
```json
{"app":"info-aggregator","version":"0.1.0","docs":"/docs"}
```

### 运行测试
```bash
cd backend
pytest tests/ -v
```

---

## 📋 启动清单

| 步骤 | 命令 | 预期结果 |
|------|------|----------|
| 1. 启动数据库 | `docker-compose up -d postgres redis` | 容器运行 |
| 2. 检查Python | `python --version` | Python 3.11+ |
| 3. 创建虚拟环境 | `python -m venv venv` | venv目录创建 |
| 4. 激活虚拟环境 | `venv\Scripts\activate` | 提示符变化 |
| 5. 安装依赖 | `pip install -r requirements/dev.txt` | 安装成功 |
| 6. 运行迁移 | `alembic upgrade head` | 迁移完成 |
| 7. 启动后端 | `uvicorn app.main:app --reload` | 服务运行在8000 |
| 8. 启动前端 | `npm run dev` | 服务运行在3000 |

---

## 🔧 常见问题

### PostgreSQL连接失败
- 检查PostgreSQL服务状态
- 验证DATABASE_URL配置
- 确认数据库已创建

### Redis连接失败
- 检查Redis服务状态
- 验证REDIS_URL配置
- 测试连接: `redis-cli ping`

### 端口占用
```bash
# 查看端口占用
netstat -ano | findstr ":8000"
netstat -ano | findstr ":3000"

# 更改端口
# 后端: uvicorn app.main:app --port 8001
# 前端: npm run dev -- -p 3001
```

### Python依赖问题
```bash
# 清理重装
pip uninstall -y -r requirements/dev.txt
pip install -r requirements/dev.txt
```

---

## 📞 下一步

选择启动方式并执行对应命令：

**新手推荐**: 使用 Docker Desktop (方式1)
**开发者**: 本地Python开发模式 (方式2)
**无Docker环境**: 完整手动安装 (方式3)

启动成功后访问:
- http://localhost:3000 - 前端界面
- http://localhost:8000/docs - API文档

---

*此指南由Claude Code自动生成*
