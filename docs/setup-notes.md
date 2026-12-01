# 本地 PostgreSQL 启动记录

在 Windows PowerShell 中进入项目目录，启动 Docker Desktop，然后启动数据库并等待健康检查。

```powershell
cd D:\codex\ai-support-desk
docker desktop start
docker compose -p ai-support-desk -f compose.yml up -d --wait db
```

检查数据库是否接受查询：

```powershell
docker compose -p ai-support-desk -f compose.yml exec -T db psql -U postgres -d app -c "SELECT current_database();"
```

2026-12-01 本机验证：容器报告 `Healthy`，查询返回 `app`。

## 排查记录

如果 Docker 报找不到 `dockerDesktopLinuxEngine` 管道，先执行 `docker version` 检查能否看到 Server 版本。此次启动 Docker Desktop 后，重新运行上述 Compose 命令，数据库恢复可用。
