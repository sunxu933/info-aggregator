# Info Aggregator 服务管理手册

> 本手册描述 **2026-10-27 之后的实际拓扑**。旧版手册描述的
> "WSL Linux Python + Docker 容器 + 动态 Redis IP" 流程已经废弃
> （本机没有 docker 命令，容器 IP 也会随重启漂移）。

## 一键启动（推荐）

**Windows 下双击**：`start-all.bat`
或命令行：

```bash
backend\venv\Scripts\python.exe scripts\start_all.py
```

启动脚本自动完成：

1. ✅ 启动/校验 **WSL 内的 Redis**（`127.0.0.1:6379`，WSL2 localhost 转发）
2. ✅ 启动 **Backend API**（:8000，Windows 原生 Python，无控制台窗口）
3. ✅ 启动 **Celery Worker** ×2（fetch 队列 + discovery 队列）
4. ✅ 启动 **Celery Beat**（定时调度）
5. ✅ 启动 **Frontend**（:3000，Next.js dev）
6. ✅ 等待 :8000 / :3000 就绪并输出结果
7. ✅ 进程 PID 写入 `logs/*.pid`（停止时按 PID 精确回收）

`start.bat` / `start-stable.bat` 是 `start-all.bat` 的别名；
`setup-redis.bat` 是 `scripts/start_redis.py` 的别名。

## 一键停止

```bash
backend\venv\Scripts\python.exe scripts\stop_all.py
```

停止顺序：PID 文件登记的进程 → :8000 / :3000 端口兜底 → PowerShell CIM 扫描 celery 进程。
**Redis 与 PostgreSQL 不会被停止**（常驻依赖，下次启动复用）。

## 单独操作

```bash
# 只启动/校验 Redis
backend\venv\Scripts\python.exe scripts\start_redis.py
backend\venv\Scripts\python.exe scripts\start_redis.py --check

# 查看所有服务状态
check-services.bat
```

## 服务访问

| 服务 | 地址 | 鉴权 |
|------|------|------|
| 前端 | http://localhost:3000 | 登录后使用 |
| API | http://localhost:8000 | JWT |
| Swagger | http://localhost:8000/docs | 公开（由 `ENABLE_DOCS` 控制） |
| 健康检查 | http://localhost:8000/health | 公开 |

## 运行拓扑

```
Windows (原生)                        WSL (Ubuntu)
┌────────────────────────────┐        ┌──────────────────────┐
│ Backend API      :8000     │        │ redis-server :6379   │
│ Celery Worker ×2           │◄──────►│  (WSL2 localhost      │
│ Celery Beat                │        │   forwarding → Windows)│
│ Frontend Next.js :3000     │        └──────────────────────┘
│ PostgreSQL 16     :5433    │
└────────────────────────────┘
```

- 所有 Python 服务跑 **Windows 原生 Python**（`backend/venv`）。
- Redis 跑 **WSL 内的 `redis-server`**；WSL2 的 localhost 转发让 Windows 侧
  直接用 `127.0.0.1:6379`，**不再需要** netsh portproxy 或 socat 转发。
- PostgreSQL 是 Windows 原生服务（pgvector 已安装）。

## 日志位置

| 服务 | 日志 |
|------|------|
| Backend | `logs/backend.log` |
| Celery Worker | `logs/celery-worker.log` |
| Celery Beat | `logs/celery-beat.log` |
| Frontend | `logs/frontend.log` |
| Redis | `wsl -d Ubuntu -e redis-cli -p 6379 info` |

## 常见问题

### Q: Backend 起不来，日志报 `UnicodeDecodeError: 'gbk' codec`
历史问题：slowapi 会隐式读 `.env`，用平台默认编码（cp936）解码 UTF-8 的 `.env`
导致崩溃。**已修复** —— slowapi 现在指向专用的 ASCII 文件
`backend/ratelimit.env`，不再碰 `.env`。
启动器也统一设置 `PYTHONUTF8=1` 作为兜底。

### Q: 启动后 Backend 显示 ❌
看 `logs/backend.log`。常见原因：端口 8000 被占用 → 先跑 `stop-all.bat` 再启动。

### Q: 提示 "Redis did not become reachable"
WSL 没起来或 redis-server 没装。手动拉起：

```bash
wsl -d Ubuntu -e bash -lc "redis-server --daemonize yes --port 6379 --bind 127.0.0.1 --save '' --appendonly no"
```

如果 `wsl -d Ubuntu` 报网络模式错误，先 `wsl --shutdown` 再重试。

### Q: Redis 端口是 6379 还是 6380？
**6379**。旧的 6380 是一条失效的 `netsh interface portproxy` 规则
（指向已不存在的 WSL IP），已删除。任何指向 6380 的配置都会挂到超时。

### Q: 知乎等网站抓取 403
知乎有严格反爬（需 cookies），属正常限制，不影响整体工作流。

### Q: 任务提交报 503 "Task broker is unavailable"
Redis/broker 不可达。检查 `scripts\start_redis.py --check`。
任务不会入队，不会丢数据，只是没被消费。

## 开机自启

可配置 Windows 计划任务（ONSTART）执行 `start-all.bat`。
注意 Redis 依赖 WSL，计划任务需先确保 WSL 可用（脚本内会先探测）。
