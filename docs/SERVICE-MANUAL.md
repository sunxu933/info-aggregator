# Info Aggregator 服务管理手册

## 一键启动（推荐）

**Windows 下双击**：`start-all.bat`
或命令行执行：
```bash
start-all.bat
```

**手动方式（WSL 内）**：
```bash
wsl -d Ubuntu -e bash /mnt/f/学习/opensearch/info-aggregator/scripts/start-all.sh
```

启动脚本自动完成 7 件事：
1. ✅ 检查/启动 WSL Docker 环境
2. ✅ 检查/启动 info-redis、info-postgres 容器
3. ✅ **动态获取 Redis 容器 IP 并自动更新 .env**（不再硬编码，容器重启后 IP 变化也不怕）
4. ✅ 检查 Python 依赖（缺失时自动用清华镜像安装）
5. ✅ 清理残留进程（避免端口/队列冲突）
6. ✅ 启动 Backend API + Celery Worker + Beat（setsid 持久化）
7. ✅ 健康检查全部服务并输出报告

## 一键停止

**Windows 下双击**：`stop-all.bat`
或：
```bash
wsl -d Ubuntu -e bash /mnt/f/学习/opensearch/info-aggregator/scripts/stop-all.sh
```

## 开机自启

已配置 Windows 计划任务 **`InfoAgg-All`**（ONSTART），开机自动执行智能启动脚本。

## 服务访问

| 服务 | 地址 |
|------|------|
| 前端 | http://localhost:3000 |
| API | http://localhost:8000 |
| Swagger | http://localhost:8000/docs |

## 日志位置

| 服务 | 日志 |
|------|------|
| Backend | `wsl -d Ubuntu -e tail -f /tmp/backend-api.log` |
| Celery Worker | `wsl -d Ubuntu -e tail -f /tmp/celery-worker.log` |
| Celery Beat | `wsl -d Ubuntu -e tail -f /tmp/celery-beat.log` |

## 常见问题

### Q: 启动后 Backend 显示 ❌
查看日志：`wsl -d Ubuntu -e tail -50 /tmp/backend-api.log`
常见原因：端口 8000 被占用 → 先运行 `stop-all.bat` 再启动。

### Q: Docker 无法启动 (metadata.db timeout)
WSL 数据目录损坏，重启 WSL 解决：
```bash
wsl --shutdown
wsl -d Ubuntu -e echo ok
```
然后重新运行 `start-all.bat`。

### Q: 知乎等网站抓取 403
知乎有严格反爬（需 cookies），属正常限制，不影响整体工作流。

### Q: Redis IP 变了？
不需要手动处理。启动脚本每次自动获取容器当前 IP 并更新 `.env`。

## 架构说明

```
Windows                    WSL (Ubuntu, Linux Python 3.12)
┌──────────────┐           ┌──────────────────────────┐
│ start-all.bat│──wsl───► │ start-all.sh (智能启动)    │
│ Frontend:3000│           │  ├─ Backend API :8000     │
│ (Next.js)    │           │  ├─ Celery Worker         │
└──────────────┘           │  └─ Celery Beat           │
                           │       ↓ 直连              │
                           │ Docker: Redis 172.17.x.x  │
                           │        PostgreSQL :5433   │
                           └──────────────────────────┘
```

> 注: 所有 Python 服务使用 **WSL Linux Python** 运行（可直连 Docker 网桥 IP），
> 不使用 Windows Python（无法访问 WSL 内部网络）。
