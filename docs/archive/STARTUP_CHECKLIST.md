# 信息聚合平台启动验证清单

生成时间: 2025-01-16
状态: ⏳ 准备中

---

## ✅ 已完成的准备步骤

### 1. 环境配置文件
- ✅ 已创建 `docker/.env` 文件
- ✅ 已配置基础环境变量

### 2. 测试套件
- ✅ 已创建 19 个测试文件
- ✅ 覆盖模型、服务、任务、API层

---

## 🔍 待验证项目

### Docker环境检查

```bash
# 检查Docker是否安装
docker --version

# 检查Docker服务状态
docker ps

# 检查Docker Compose
docker-compose --version
```

### 环境变量配置

```bash
# 进入docker目录
cd info-aggregator/docker

# 检查.env文件
cat .env

# 如需添加API密钥，编辑文件
notepad .env
```

### 启动数据库服务

```bash
cd info-aggregator/docker

# 仅启动数据库和Redis（不启动应用）
docker-compose up -d postgres redis

# 等待服务健康
docker-compose ps

# 查看日志
docker-compose logs postgres
docker-compose logs redis
```

### 数据库初始化

```bash
# PostgreSQL 连接测试
docker exec -it info-aggregator-postgres-1 psql -U postgres -d info_aggregator

# 在psql中运行：
\dt
\q
```

### 后端测试验证

```bash
cd info-aggregator/backend

# 检查Python环境
python --version

# 如果没有虚拟环境，创建：
python -m venv venv

# 激活虚拟环境
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

# 安装依赖
pip install -r requirements/dev.txt

# 运行测试
pytest tests/ -v

# 生成覆盖率报告
pytest tests/ --cov=app --cov-report=html
```

### 启动后端服务

```bash
cd info-aggregator/backend

# 设置环境变量
set DATABASE_URL=postgresql://postgres:postgres@localhost:5432/info_aggregator
set REDIS_URL=redis://localhost:6379/0

# 运行数据库迁移
alembic upgrade head

# 启动开发服务器
uvicorn app.main:app --reload --port 8000
```

### 启动前端服务

```bash
cd info-aggregator/frontend

# 安装依赖
npm install

# 启动开发服务器
npm run dev
```

### 完整Docker启动

```bash
cd info-aggregator/docker

# 启动所有服务
docker-compose up -d

# 查看所有服务状态
docker-compose ps

# 查看服务日志
docker-compose logs -f backend
docker-compose logs -f frontend
```

---

## 🧪 服务验证测试

### 1. 健康检查测试

```bash
# 测试后端健康检查
curl http://localhost:8000/health

# 预期输出:
# {"status":"healthy","app":"info-aggregator","environment":"development"}
```

### 2. API根端点测试

```bash
# 测试API根端点
curl http://localhost:8000/

# 预期输出:
# {"app":"info-aggregator","version":"0.1.0","docs":"/docs"}
```

### 3. API文档访问

```bash
# 在浏览器打开
start http://localhost:8000/docs
```

### 4. 前端访问

```bash
# 在浏览器打开
start http://localhost:3000
```

### 5. 测试验证

```bash
cd info-aggregator/backend

# 运行所有测试
pytest tests/ -v

# 预期: 大部分测试通过（部分可能需要真实API密钥）
```

---

## 📋 端口占用检查

```bash
# 检查端口占用情况
netstat -ano | findstr ":3000"
netstat -ano | findstr ":8000"
netstat -ano | findstr ":5432"
netstat -ano | findstr ":6379"
```

---

## 🔧 故障排查

### Docker启动失败

```bash
# 检查Docker Desktop是否运行
# Windows: 检查系统托盘

# 重启Docker服务
docker-compose down
docker-compose up -d
```

### 数据库连接失败

```bash
# 检查PostgreSQL容器状态
docker-compose ps postgres

# 查看PostgreSQL日志
docker-compose logs postgres

# 重启PostgreSQL
docker-compose restart postgres
```

### Python依赖问题

```bash
# 清理并重新安装
pip uninstall -y -r requirements/dev.txt
pip install -r requirements/dev.txt
```

### 前端构建失败

```bash
# 清理缓存
cd info-aggregator/frontend
rmdir /s node_modules
del package-lock.json
npm install
```

---

## ✨ 成功启动后的访问地址

| 服务 | URL | 用途 |
|------|-----|------|
| 前端 | http://localhost:3000 | 主界面 |
| 后端API | http://localhost:8000 | API服务 |
| API文档 | http://localhost:8000/docs | Swagger文档 |
| 健康检查 | http://localhost:8000/health | 服务状态 |

---

*此清单由Claude Code自动生成*
