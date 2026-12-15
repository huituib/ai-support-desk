# 项目问题与排错汇总（Troubleshooting）

汇总 `ai-support-desk` 开发与学习过程中真实遇到的问题、根本原因及解决方法，方便后续排错复查。

---

## 1. Docker `docker info` / `compose up` 报找不到命名管道

- **现象**：`docker --version` 正常输出版本，但执行 `docker info` 或 `docker compose up` 报错：
  `open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified`
- **原因**：Docker 是客户端-服务端架构。`docker --version` 只查本地 CLI 客户端；`docker info` 需要通过 Windows 命名管道连上跑在 WSL2 里的后台引擎（daemon），而此时 Docker Desktop 尚未启动。
- **解决方法**：
  1. 启动 Docker Desktop（或命令行执行 `docker desktop start`）；
  2. 用 `docker version` 确认能看到 `Server: linux/amd64`，再重新执行 Compose 命令。

---

## 2. Windows 上执行 Git 提示 `LF will be replaced by CRLF`

- **现象**：`git add` 时出现黄色提示 `LF will be replaced by CRLF the next time Git touches it`。
- **原因**：Linux/Mac 使用 `LF` 换行，Windows 传统使用 `CRLF`。Windows 版 Git 默认启用 `core.autocrlf`，会在入库和检出时自动转换换行符。
- **解决方法**：**这不是错误**，可安全忽略（如需团队统一规范，可通过仓库 `.gitattributes` 锁定换行符）。

---

## 3. 启动后端或迁移时提示 `UserWarning: ... is "changethis"`

- **现象**：运行 `alembic` 或 `backend` 时打印 3 条警告，提示 `SECRET_KEY`、`DATABASE_URL password`、`FIRST_SUPERUSER_PASSWORD` 仍为 `"changethis"`。
- **原因**：`backend/app/core/config.py` 启动时会校验 `.env` 注入的密钥，防止误将模板占位符带到线上；开发模式（`FASTAPI_ENV=development`）发警告，非开发模式会直接抛 `ValueError` 拒绝启动。
- **解决方法**：本机开发练习无妨；**正式部署上线前必须在 `.env` 中全部替换为强随机密钥与密码**。

---

## 4. Swagger 调接口报 `422` — `Invalid control character`

- **现象**：在 `/docs` 提交 JSON 请求体返回 `422 Unprocessable Entity`，响应 `detail` 里的 `msg` 显示 `Invalid control character`。
- **原因**：属于典型“JSON 格式错”而非业务逻辑错——往 JSON 字符串字段里粘贴了真实回车换行符（JSON 规范禁止字符串内直接出现未转义换行；同理键和字符串必须用双引号、最后一项不能有多余逗号）。
- **解决方法**：看响应 `detail` 里的 `loc`（定位）和 `msg`（原因），把字符串内部的真实换行改成 `\n`，修正 JSON 语法后重发。

---

## 5. 注册或调接口报 `401 Not authenticated`

- **现象**：想注册新用户或调接口时收到 `401 Not authenticated`。
- **原因**：
  1. 调错了端点：点到了仅限超级管理员调用的 `POST /api/v1/users/`，而不是公开注册入口 `POST /api/v1/users/signup`；
  2. 请求未携带有效的 `Authorization: Bearer <token>` 请求头，在 `backend/app/api/deps.py` 入口门卫处被拦截。
- **解决方法**：
  1. 普通用户注册改调 `POST /api/v1/users/signup`；
  2. 调受保护接口前先在 Swagger 右上角点 **Authorize** 登录挂载 JWT；
  3. **排查习惯**：遇到 `401`/`403` 先确认自己调的到底是不是目标端点。

---

## 6. 查/改/删单个 Item 报 `404 Item not found`

- **现象**：调用 `GET / PUT / DELETE /api/v1/items/{id}` 返回 `404 Item not found`。
- **原因**：直接使用了 Swagger 文档自带的示例占位 UUID（如 `3fa85f64-...`）。它是合法 UUID（绕过了 `422` 格式校验），但数据库里根本没有这条记录。
- **解决方法**：文档里的 Example Value 全是假数据；先用 `POST /api/v1/items/` 创建或 `GET /api/v1/items/` 查询，复制真实返回的 `id` 再操作。

---

## 7. 同一 `POST /items/` 点两次出现两条重复记录

- **现象**：对同一个创建请求连续点两次 Execute，列表出现两条同标题、不同 `id` 的记录。
- **原因**：**不是 Bug**，而是 HTTP `POST` 天生**不幂等**（每次调用都是“新建”）；相比之下 `GET` / `PUT` / `DELETE` 在语义上是幂等的。
- **解决方法**：正常特性；前端通过 `mutation.isPending` 禁用连点防误触，重要业务接口（如下单/支付）可进一步引入幂等键（Idempotency-Key）。

---

## 8. 改完 `models.py` 后本地无迁移文件 & 旧表加非空列风险

- **现象**：
  1. 仅修改 `backend/app/models.py`，数据库不会自动加列，直接查新字段会触发 `500`（`column item.status does not exist`）；
  2. `backend` 镜像在构建时拷贝源码，若不挂载本地目录直接跑 `run --rm backend alembic revision ...`，容器看不到本地改动，且新迁移文件会随 `--rm` 销毁；
  3. 已有数据的旧表新增 `nullable=False` 列时，若无数据库默认值会报 `contains null values`。
- **解决方法**：
  1. 在 `models.py` 为新列设置数据库级默认值 `server_default="open"`，确保旧行自动回填；
  2. 执行 Alembic 时通过 Bind Mount 挂载本地目录：
     ```powershell
     docker compose -p ai-support-desk run --rm -v "${PWD}\backend\app:/app/backend/app" backend alembic revision --autogenerate -m "add status to item"
     docker compose -p ai-support-desk run --rm -v "${PWD}\backend\app:/app/backend/app" backend alembic upgrade head
     ```
  3. 严格遵守**「先升库，再上线新后端」**顺序，避免多进程抢锁或新代码访问不存在的列。

---

## 9. `docker compose up -d --build backend` 连 Docker Hub 超时

- **现象**：执行 `--build` 时报错：
  `failed to solve: failed to fetch oauth token: Post "https://auth.docker.io/token": ... connectex: A connection attempt failed`
- **原因**：`--build` 阶段 Docker BuildKit 需要联网连 Docker Hub 校验/拉取基础镜像，当前网络直连 `auth.docker.io` 超时受阻。
- **解决方法**：
  - **方案 A（推荐，仅改 `.py` 代码时 0 联网秒生效）**：复用本地已构建好的镜像（不加 `--build`），再把改动文件拷贝进容器可写层，自动触发 `fastapi dev` 热重载：
    ```powershell
    docker compose -p ai-support-desk up -d --no-build backend
    docker compose -p ai-support-desk cp backend/app/models.py backend:/app/backend/app/models.py
    docker compose -p ai-support-desk cp backend/app/api/routes/items.py backend:/app/backend/app/api/routes/items.py
    ```
    也可另开终端运行 `docker compose -p ai-support-desk watch --no-up` 实现保存即同步。
  - **方案 B（根治方案，已验证通过）**：在代理软件中开启「允许局域网连接（Allow LAN）」，并在 Docker Desktop 的 `Settings → Resources → Proxies` 将「Docker Desktop 代理」设为手动代理 `http://127.0.0.1:7890` 后重启（若原本显示“系统代理”仍超时，改为手动填写具体端口最稳）。

---

## 10. Git 推送 / 同步 GitHub 报错 `Recv failure: Connection was reset`

- **现象**：在 VS Code 点击「同步更改」或命令行执行 `git push` / `git pull` 时报错：
  `fatal: unable to access 'https://github.com/huituib/ai-support-desk.git/': Recv failure: Connection was reset`
- **原因**：国内直连 GitHub 443 端口连接被重置，本地 Git 尚未配置走本地代理端口（即便 Docker 已配代理，Git 仍需单独配置）。
- **解决方法**：
  1. 查询本机 Windows 系统代理端口（本机为 `127.0.0.1:7890`）：
     ```powershell
     Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' | Select-Object ProxyEnable, ProxyServer
     ```
  2. 为 Git 配置全局代理并推送（配一次后 VS Code 同步也会自动生效）：
     ```powershell
     git config --global http.proxy http://127.0.0.1:7890
     git config --global https.proxy http://127.0.0.1:7890
     git push
     ```
  3. 如未来关闭代理软件导致 Git 报连不上本地代理，可执行取消命令：
     ```powershell
     git config --global --unset http.proxy
     git config --global --unset https.proxy
     ```

---

## 11. 全局 Agent 查询报 `502 AI service timed out`（30 秒超时）

- **现象**：前端点击「运行 Agent」执行跨工单汇总任务时，等待约 30 秒后右上角弹出超时报错（后端返回 `502 Bad Gateway`）。
- **原因**：`backend/app/core/ai.py` 中 `httpx.Client(timeout=30.0)` 沿用了早期单轮短文本的 30 秒超时；接入 `deepseek-v4-pro` 并携带 6 个 Function Calling 工具 Schema 与多张工单上下文推理汇总时，单轮生成耗时可能超过 30 秒。
- **解决方法**：
  1. 在 `backend/app/core/config.py` 新增可配置项 `AI_TIMEOUT_SECONDS: float = 90.0`；
  2. 在 `backend/app/core/ai.py` 改为分层超时 `httpx.Timeout(connect=10.0, read=settings.AI_TIMEOUT_SECONDS, write=30.0, pool=10.0)`：网络断连 10 秒内快速失败，连上后给模型最长 90 秒推理生成。

---

## 12. 100 并发压测触发 `SQLAlchemy QueuePool limit of size 5 overflow 10 reached`（30 秒死锁雪崩）

- **现象**：10 / 50 并发压测均稳定在 `~300 RPS`、`0.00%` 错误率，但压到 100 并发时突然 100% 请求卡满 30 秒超时，后端日志报：
  `sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached, connection timed out, timeout 30.00`
- **原因**：经典的 **FastAPI AnyIO 线程池（默认 40 线程）与 SQLAlchemy 连接池（默认 5 + 10 = 15 连接）饥饿死锁**。当单 Worker 瞬时涌入超过 40 个请求时，前 15 个请求拿走全部 DB 连接并在 `Depends(get_db)` 切换阶段让出线程，后续 40 个请求立刻占满全部 40 个线程池线程并阻塞在 `pool.connect()` 等连接，导致前 15 个持有连接的请求抢不到空闲线程去执行 `session.close()` 归还连接，形成循环等待死锁直至 `pool_timeout=30s` 触发雪崩。
- **解决方法**：
  1. **第 1 轮调优**：在 `backend/app/core/db.py` 将连接池提升为 `pool_size=20, max_overflow=25`（总上限 `45 > 40` 线程数），并在 `compose.yml` 将 PostgreSQL `max_connections` 提升至 `300`。饥饿死锁解除，100 并发错误率从 `100%` 骤降至 `3.74%`、RPS 从 `3.3` 升至 `104.6`，但因 HTTP/1.1 Keep-Alive 长连接在 4 个 Worker 间分配倾斜，单 Worker 瞬时超 45 连接仍会触发 `pool_timeout=10s`（P95 ≈ 10.2s）。
  2. **第 2 轮最终调优**：在 `backend/app/core/db.py` 进一步将每 Worker 连接池调优为 `pool_size=25, max_overflow=40`（每 Worker 最多 65 连接，`4 × 65 = 260 < 300`），并设置 `pool_timeout=10, pool_recycle=1800`。复测 100 并发达到 **`288.2 RPS`、`P95 627.8ms`、`0.00%` 错误率**，彻底根治。

---

## 13. `docker compose restart backend` 后立刻运行压测脚本报 `httpx.ConnectError: All connection attempts failed`

- **现象**：将 `docker compose restart backend` 和 `docker compose exec backend python scripts/benchmark_concurrency.py` 连在一起执行时，脚本首条登录请求立刻报 `httpcore.ConnectError: All connection attempts failed`。
- **原因**：`docker compose restart` 在容器进程刚拉起时即返回，但容器内 `fastapi run --workers 4` 需要约 2 秒完成应用加载与 8000 端口监听；脚本在 0 秒抢跑发起请求时端口尚未就绪。
- **解决方法**：重启容器后等待 2～3 秒（或先跑 `docker compose -p ai-support-desk ps` 看到 `healthy`）再执行压测或演示脚本。

---

## 通用排错第一步清单

1. **后端接口报 `500` 或起不来**：先看日志 `docker compose -p ai-support-desk logs --tail 50 backend`（比瞎猜准十倍）。
2. **Docker 连不上引擎**：先跑 `docker version` / `wsl --status`，确认 Docker Desktop 已启动。
3. **接口报 `4xx`**：`401` 查 Token 和端点、`403` 查角色与 `owner_id`、`404` 查 URL 和真实 ID、`422` 看 `detail` 里的 `loc` 和 `msg`。

---

## 新增问题记录模板

```markdown
## N. <一句话描述问题>

- **现象**：<具体报错信息或异常表现>
- **原因**：<根因分析>
- **解决方法**：<具体命令或修改步骤>
```
