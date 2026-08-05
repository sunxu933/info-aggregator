# WSL2 Docker 网络限制说明

## 问题描述

Windows 无法通过 TCP 连接到 WSL2 Docker 容器暴露的端口。这是一个 WSL2 的已知架构限制。

**表现：**
- 从 Windows 客户端无法连接到 WSL2 Docker 的端口映射（如 127.0.0.1:6380）
- ICMP (ping) 可以工作，但 TCP 连接失败
- PowerShell `Test-NetConnection` 显示 TCP 连接被拒绝

## 当前配置

为使应用能够正常启动，已修改配置：

```env
CELERY_ALWAYS_EAGER=true
CELERY_EAGER_PROPAGATES=true
```

这使得 Celery 任务在调用进程中同步执行，不需要 Redis broker。

## 可能的解决方案

### 1. 使用 Docker Desktop
- Docker Desktop 在 Windows 上有更好的网络集成
- 可以替代 WSL2 Docker

### 2. 在 WSL2 中运行服务
- 需要访问 Docker 的服务（如 Celery Worker/Beat）
- 直接在 WSL2 内部运行，通过 Docker 网络连接

### 3. 使用 Windows 原生服务
- 在 Windows 上安装原生 Redis
- 使用 Windows 原生 PostgreSQL（已配置）

### 4. 等待 WSL2 改进
- 较新的 Windows 11 版本可能支持更好的 localhost 转发

## 验证

当前配置下：
- Backend API 正常工作
- Frontend 正常工作
- 任务会同步执行（不通过 Redis 队列）
- 定时任务功能暂时不可用
