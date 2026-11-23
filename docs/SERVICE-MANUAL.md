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

1. ✅ 启动/校验 **Redis（Windows 原生服务 Memurai）**（`127.0.0.1:6379`）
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
Windows (原生)
┌────────────────────────────┐
│ Backend API      :8000     │
│ Celery Worker ×2           │
│ Celery Beat                │
│ Frontend Next.js :3000     │
│ PostgreSQL 副本   :5433    │
│ Memurai (Redis)   :6379    │
└────────────────────────────┘
         │
         │  DATABASE_URL (backend/.env，唯一真源)
         ▼
腾讯云 CVM  134.175.247.82:5432   ← 生产库 PostgreSQL 16 + pgvector
微信云托管容器 info-api            ← 小程序后端，同样连这个 CVM
```

- 所有 Python 服务跑 **Windows 原生 Python**（`backend/venv`）。
- Redis 是 **Windows 原生服务 `Memurai`**（4.1.8 / Redis 7.2 API 兼容，
  装在 `D:\Memurai`，自动启动）。2026-10-29 从 WSL 迁出：Redis 住在 WSL 时，
  发行版被空闲拆除就会带走 Redis，形成"Redis 断 → 客户端断连 → 发行版被拆 →
  Redis 再无人拉起"的死循环。现在**整套栈不依赖 WSL**。
- 连接地址没变（`127.0.0.1:6379`），应用侧零配置改动。
- **2026-11-19 起生产库迁到腾讯云 CVM**（Neon 额度耗尽）。本机 `:5433` 的
  PostgreSQL 只是生产库的一份**副本**（Windows 原生服务，pgvector 已安装），
  不是生产库本身。
- **2026-11-22 17:45 起 CVM 实例完全不可达**，本机栈已切回 `:5433` 副本
  运行（`backend/.env` 的 `DATABASE_URL` 指向本机）。CVM 恢复后用
  `backend\venv\Scripts\python.exe scripts\db_endpoint.py switch cvm` 切回。
- **判断哪个库在用**：`scripts\db_endpoint.py status`（只输出 `host:port/db`，
  绝不打印口令）；`scripts\db_endpoint.py probe --endpoint cvm` 可以问"CVM 回来了吗"。

## 日志位置

| 服务 | 日志 |
|------|------|
| Backend | `logs/backend.log` |
| Celery Worker | `logs/celery-worker.log` |
| Celery Beat | `logs/celery-beat.log` |
| Frontend | `logs/frontend.log` |
| Redis | `D:\Memurai\memurai-cli.exe -h 127.0.0.1 -p 6379 INFO` |

## 常见问题

### Q: Backend 起不来，日志报 `UnicodeDecodeError: 'gbk' codec`
历史问题：slowapi 会隐式读 `.env`，用平台默认编码（cp936）解码 UTF-8 的 `.env`
导致崩溃。**已修复** —— slowapi 现在指向专用的 ASCII 文件
`backend/ratelimit.env`，不再碰 `.env`。
启动器也统一设置 `PYTHONUTF8=1` 作为兜底。

### Q: 启动后 Backend 显示 ❌
看 `logs/backend.log`。常见原因：端口 8000 被占用 → 先跑 `stop-all.bat` 再启动。

### Q: 提示 "Redis does not answer PING"
Redis 是 Windows 服务 `Memurai`。手动拉起：

```powershell
Start-Service Memurai
# 或
backend\venv\Scripts\python.exe scripts\start_redis.py
```

看门狗每 5 分钟也会体检一次 PING 并自动拉起（实测故障注入：停服务 → 3 秒内恢复）。

### Q: Memurai 自己停了（Developer 版 10 天限制）
Developer Edition 到期会自动关机。对策已配好：服务挂了 1 分钟后自动重启
（`sc failure Memurai ... actions= restart/60000/...`），看门狗也会兜底。
根治办法是换 Vendor Edition。

### Q: Redis 端口是 6379 还是 6380？
**6379**。旧的 6380 是一条失效的 `netsh interface portproxy` 规则
（指向已不存在的 WSL IP），已删除。任何指向 6380 的配置都会挂到超时。
（2026-10-31：WSL 里那个发布在 `127.0.0.1:26379` 的第三方 redis 容器
`octo-redis-1` 也已随 octo 项目一并清除；该端口现在无监听。）

### Q: 知乎等网站抓取 403
知乎有严格反爬（需 cookies），属正常限制，不影响整体工作流。

### Q: 任务提交报 503 "Task broker is unavailable"
Redis/broker 不可达。检查 `scripts\start_redis.py --check`。
任务不会入队，不会丢数据，只是没被消费。

## 开机自启

已注册计划任务（`scripts/register_watchdog_tasks.py`，幂等）：

| 任务 | 触发 | 作用 |
|------|------|------|
| `InfoAggregatorWatchdog` | **开机** + 每 5 分钟 | 体检 6379/8000/3000 + celery 进程 + **应用配置里那个数据库端点**，谁死拉谁 |

- 以 **SYSTEM** 身份运行（`<UserId>S-1-5-18</UserId>`，不要写
  `<LogonType>ServiceAccount</LogonType>`——那个值会被 schtasks 拒绝）。
  原因是 S4U 在"开机且无人登录"时必然登录失败（0x8007052E）。
- `InfoAggregatorWatchdogLogon` **已停用**：它在 SYSTEM 主任务面前纯属冗余，
  而它的 LogonTrigger + S4U 每次开机都会留下一条 ERROR 日志（会被误当真故障）。
- 2026-11-23 起看门狗新增**数据库端点检查**：以前只探本机 5433，
  生产 CVM 挂了 24 小时它还报 all_ok=True。现在探的是
  `backend/.env` 的 `DATABASE_URL`（远端不通时修不了，但每 5 分钟会在
  `logs/watchdog.log` 留一条 `database: FAIL`）。

卸载：

```powershell
schtasks /Delete /TN InfoAggregatorWatchdog /F
```
