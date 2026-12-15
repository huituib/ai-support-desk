# Linux 生产环境部署手册（Docker Compose + Nginx）

本手册说明如何将 **AI Support Desk** 部署到一台标准 Linux 服务器（Ubuntu 22.04 / 24.04 或 Debian 12），也支持在本地 Windows Docker Desktop 一键演练三层生产架构。

---

## 1. 生产架构拓扑

```text
用户浏览器 / 外部 MCP 客户端
        │   HTTP :80 / HTTPS :443
        ▼
  Nginx (nginx:1.27-alpine)         ← 对外唯一暴露端口，Gzip + 安全头 + AI 120s 长超时
        │   Docker internal 私有网桥
        ▼
  FastAPI (4 Workers + 65 连接池)    ← 内网 8000，不暴露宿主机端口
        │
        ▼
  PostgreSQL 18 (max_connections=300) ← 内网 5432，数据挂载 prod-db-data 持久卷
```

---

## 2. Linux 服务器从零上线步骤

### 2.1 安装 Docker 与 Docker Compose 插件

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker
docker version && docker compose version
```

### 2.2 拉取仓库并准备强密钥配置

```bash
git clone https://github.com/huituib/ai-support-desk.git
cd ai-support-desk
```

1. **配置 `.env`（强密码校验）**：
   系统在 `FASTAPI_ENV=production` 模式下会自动拒绝 `changethis` 默认密钥，请生成强随机值：
   ```bash
   # 生成 64 位随机 SECRET_KEY
   openssl rand -hex 32
   ```
   编辑 `.env`，至少修改以下 4 项：
   - `SECRET_KEY=<上面生成的 64 位随机串>`
   - `POSTGRES_PASSWORD=<高强度数据库密码>`
   - `FIRST_SUPERUSER=<你的管理员邮箱>`
   - `FIRST_SUPERUSER_PASSWORD=<高强度管理员密码>`
   - `FRONTEND_HOST=https://desk.yourdomain.com`（按实际域名填写）

2. **配置 `.env.local`（大模型密钥，已加入 `.gitignore` 绝不入库）**：
   ```bash
   cp .env.local.example .env.local
   nano .env.local
   ```
   填入真实 `AI_API_BASE`、`AI_API_KEY`、`AI_MODEL`（如 DeepSeek `deepseek-chat` / `deepseek-v4-pro`）。

### 2.3 构建镜像并启动三层服务

```bash
docker compose -f compose.prod.yml -p ai-support-desk-prod up -d --build
```

### 2.4 初始化数据库表结构与管理员账号

首次上线必须执行 Alembic 迁移与初始数据脚本（后续版本更新同样执行 `alembic upgrade head`）：

```bash
docker compose -f compose.prod.yml -p ai-support-desk-prod exec backend alembic upgrade head
docker compose -f compose.prod.yml -p ai-support-desk-prod exec backend python app/initial_data.py
```

### 2.5 验证服务健康状态

```bash
# 1. 查看三层容器状态（应全部为 healthy）
docker compose -f compose.prod.yml -p ai-support-desk-prod ps

# 2. 验证 Nginx 自身健康检查
curl -i http://127.0.0.1/nginx-health

# 3. 验证经由 Nginx 转发到 FastAPI 的后端健康检查
curl -i http://127.0.0.1/api/v1/utils/health-check/
```

---

## 3. 配置 HTTPS 证书（可选，推荐生产启用）

1. 将域名 `desk.yourdomain.com` 的 A 记录解析到服务器公网 IP，并放行云服务器安全组 `80` 与 `443` 端口；
2. 在宿主机安装 Certbot 签发免费 Let's Encrypt 证书：
   ```bash
   sudo apt update && sudo apt install -y certbot
   sudo certbot certonly --standalone -d desk.yourdomain.com
   ```
3. 在 `compose.prod.yml` 的 `nginx` 服务中挂载 `/etc/letsencrypt:/etc/letsencrypt:ro` 并映射 `443:443`，取消 `deploy/nginx/nginx.conf` 底部 HTTPS 模板注释并重启 Nginx。

---

## 4. 在本地 Windows Docker Desktop 演练生产架构（无需云服务器）

为了避免和日常开发的 `8000` / `80` 端口及 `changethis` 开发配置冲突，可在 PowerShell 中用 `8088` 端口一键演练完整三层架构：

```powershell
# 启动 Nginx(:8088) -> FastAPI(内网) -> PostgreSQL(内网)
$env:NGINX_HTTP_PORT="8088"
$env:FASTAPI_ENV="development"
docker compose -f compose.prod.yml -p ai-support-desk-prod up -d

# 首次初始化 prod-db-data 表结构与管理员
docker compose -f compose.prod.yml -p ai-support-desk-prod exec backend alembic upgrade head
docker compose -f compose.prod.yml -p ai-support-desk-prod exec backend python app/initial_data.py

# 浏览器访问 http://localhost:8088 即可体验经由 Nginx 反向代理的完整系统！
# 演练结束后一键清理（不影响日常开发的 ai-support-desk 环境）：
docker compose -f compose.prod.yml -p ai-support-desk-prod down
```

---

## 5. 日常运维常用命令

```bash
# 查看各层实时日志
docker compose -f compose.prod.yml -p ai-support-desk-prod logs -f nginx
docker compose -f compose.prod.yml -p ai-support-desk-prod logs -f backend

# 备份 PostgreSQL 生产数据库
docker compose -f compose.prod.yml -p ai-support-desk-prod exec -T db \
  pg_dump -U postgres app > backup_$(date +%Y%m%d_%H%M%S).sql

# 平滑更新代码并重建后端
git pull
docker compose -f compose.prod.yml -p ai-support-desk-prod up -d --build backend
docker compose -f compose.prod.yml -p ai-support-desk-prod exec backend alembic upgrade head
```
