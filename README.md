# AI Support Desk — 基于大模型 Agent 与 MCP 协议的智能工单处理系统

> 一套从零演进、无黑盒框架依赖的全栈智能客服工单平台：集成**原生 Python Function Calling 工单 Agent（方案 B 人在回路）**、**标准 MCP 2025-03-26 Streamable HTTP 服务端与外部客户端**、**PII 敏感信息脱敏与 RBAC 权限隔离**、**自动化评测基准与 100 并发性能调优闭环**，以及 **Nginx + Docker Compose 三层生产部署方案**。

---

## 核心特性一览

| 模块 | 核心能力 | 工程与安全设计 |
|---|---|---|
| **工单与对话系统** | 工单 CRUD、状态机（`open`/`in_progress`/`resolved`/`closed`）、优先级（`low`/`medium`/`high`/`urgent`）、组合筛选、一对多评论对话抽屉 | Alembic 迁移演进、外键 `CASCADE` 级联清理、JWT + 角色归属权强隔离 |
| **AI 辅助客服** | 一键生成客服回复草稿（`AI Draft`）、一键智能分诊优先级与理由（`AI Triage` + `Apply` 无刷新采纳） | OpenAI 兼容协议（DeepSeek / Qwen / GLM / OpenAI），正则自动脱敏邮箱/手机号/身份证/密钥并匿名化角色 |
| **原生工单 Agent（方案 B）** | 多轮 Function Calling 自主调用只读工具分析排查；写操作自动拦截进 `pending_actions` 清单，前端勾选审批后一键落库 | 零重型框架、完整可观测工具轨迹（`steps` + `duration_ms`）、`max_steps` 死循环熔断、分层超时（`connect=10s / read=90s`） |
| **标准 MCP Server & Client** | 实现 MCP `2025-03-26` JSON-RPC 2.0 Streamable HTTP 端点（`POST /api/v1/mcp`），暴露 6 个工单工具与实时统计资源 `tickets://summary` | 与 Agent 100% 复用公共工具层 `ticket_tools.py`；Bearer JWT 鉴权；写工具默认 `confirm=false` 预检锁，显式 `confirm=true` 才落库 |
| **自动化评测与压测** | 38 条离线 Pytest + 6 场景真大模型 Agent 评测脚本 + Locust 与原生 10/50/100 并发阶梯压测 | 实测定位并根治 FastAPI AnyIO 40 线程池 vs SQLAlchemy 15 连接池饥饿死锁，100 并发错误率从 `100%` 降至 `0.00%` |
| **生产部署方案** | `Nginx` 反向代理 + `FastAPI (4 Workers)` + `PostgreSQL 18` 三层容器编排 | 隐藏后端与数据库端口、AI/MCP 专属 `120s` 长超时通道、强密钥生产守卫 |

---

## 系统架构图

```mermaid
flowchart TB
    subgraph Clients["客户端层"]
        Browser["Web 浏览器 (React 19 + TS + shadcn/ui)"]
        MCPClient["外部 MCP 客户端 (Cursor / CLI MCP Client)"]
    end

    subgraph Gateway["网关层"]
        Nginx["Nginx 反向代理 (:80 / :443)\nGzip · 安全头 · AI/MCP 120s 长超时"]
    end

    subgraph Backend["应用服务层 (FastAPI · 4 Workers)"]
        Auth["JWT 鉴权与 RBAC 权限守卫 (deps.py)"]
        TicketAPI["工单与评论 REST API\n(/api/v1/items)"]
        AgentCore["原生 Function Calling Agent (方案 B)\n(/api/v1/agent/run & /execute)"]
        MCPServer["标准 MCP Streamable HTTP Server\n(/api/v1/mcp · JSON-RPC 2.0)"]
        ToolLayer["公共工具与安全层 (ticket_tools.py)\n3 只读 + 3 写工具 · 归属权校验 · PII 脱敏"]
    end

    subgraph External["存储与外部模型"]
        PG["PostgreSQL 18\n(SQLAlchemy Pool 25+40 / PG max_connections=300)"]
        LLM["外部大模型 API\n(DeepSeek / OpenAI 兼容 /chat/completions)"]
    end

    Browser --> Nginx
    MCPClient -->|"JSON-RPC 2.0 + Bearer JWT"| Nginx
    Nginx --> Auth
    Auth --> TicketAPI
    Auth --> AgentCore
    Auth --> MCPServer
    AgentCore --> ToolLayer
    MCPServer --> ToolLayer
    TicketAPI --> PG
    ToolLayer --> PG
    AgentCore -->|"httpx 分层超时 (10s/90s)"| LLM
```

---

## 方案 B：工单 Agent「人在回路」执行时序

```mermaid
sequenceDiagram
    actor User as 客服人员
    participant UI as 前端 Agent 控制台
    participant API as FastAPI Agent 循环
    participant LLM as 大模型 (DeepSeek)
    participant DB as PostgreSQL

    User->>UI: 输入自然语言指令（全局 / 单工单）
    UI->>API: POST /api/v1/agent/run
    loop 最多 max_steps 轮决策（防死循环）
        API->>LLM: messages + 6 个工具 Schema
        LLM-->>API: 返回 tool_calls
        alt 只读工具 (get_ticket / list_comments / list_tickets)
            API->>DB: 按 current_user 权限查询 + PII 脱敏
            DB-->>API: 返回脱敏结果并回传模型
        else 写工具 (update_priority / update_status / add_comment)
            API->>DB: 仅做权限与参数预检（绝不改库！）
            API-->>API: 登记进 pending_actions 待确认清单
        end
    end
    LLM-->>API: 生成最终分析结论 summary
    API-->>UI: 返回 summary + steps 轨迹 + pending_actions
    User->>UI: 审阅草稿并勾选批准操作
    UI->>API: POST /api/v1/agent/execute
    API->>DB: 二次校验权限后落库提交
    API-->>UI: 返回逐条回执，自动刷新工单与评论缓存
```

---

## 核心评测与性能压测数据（真实实测）

完整测试方法与分接口明细见 [docs/performance-report.md](docs/performance-report.md)。

### 1. 自动化测试与真实大模型 Agent 评测

| 评测维度 | 指标 | 实测结果 |
|---|---|---|
| **离线 Pytest 自动化测试** | 38 条用例（CRUD / 脱敏 / Agent / 越权 / 异常降级 / MCP） | **38 / 38 通过（100%，2.71s）** |
| **真大模型工具选择正确率** | `deepseek-v4-pro` 6 场景端到端评测（`eval_agent.py`） | **6 / 6（100.0%）** |
| **真大模型任务执行成功率** | 汇总、详情排查、宕机分诊、回复起草、状态关闭、防幻觉 | **6 / 6（100.0%）** |
| **方案 B 写拦截安全率** | 人工确认前数据库零误改率 | **6 / 6（100.0%）** |

### 2. 10 / 50 / 100 并发阶梯性能表现（4 Workers + 调优连接池）

混合真实业务配比：45% 工单列表读 / 20% 评论详情读 / 20% MCP 只读调用 / 15% 工单创建-更新-删除完整写闭环。

| 并发数 | 总请求数 (15s) | 吞吐量 (RPS) | 平均耗时 (ms) | P50 (ms) | P95 (ms) | P99 (ms) | 错误率 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| **10** | 4,751 | **316.2** | 31.6 | 30.8 | **45.6** | 51.3 | **0.00%** |
| **50** | 4,599 | **303.7** | 163.9 | 159.4 | **305.0** | 436.2 | **0.00%** |
| **100** | 4,406 | **288.2** | 340.6 | 328.9 | **627.8** | 970.4 | **0.00%** |

### 3. 高并发瓶颈定位与两轮连接池调优对比（100 并发）

| 调优阶段 | 每 Worker 连接池 | PG `max_connections` | 100 并发 RPS | 100 并发 P95 | 错误率 |
|---|---|---:|---:|---:|---:|
| **Baseline（默认配置）** | `5 + 10 = 15` | 100 | 3.3 | 30,082.7 ms | 100.00%（线程池-连接池饥饿死锁） |
| **第 1 轮调优** | `20 + 25 = 45` | 300 | 104.6 | 10,230.7 ms | 3.74%（Keep-Alive 跨 Worker 倾斜） |
| **第 2 轮（最终配置）** | `25 + 40 = 65` | 300 | **288.2（↑87.3×）** | **627.8 ms（↓97.9%）** | **0.00%** |

---

## 技术栈

- **后端**：Python 3.14、FastAPI、SQLModel、Alembic、PostgreSQL 18、httpx、PyJWT、uv
- **前端**：React 19、TypeScript 6、Vite 8、Tailwind CSS 4、shadcn/ui (Radix)、TanStack Router & Query
- **AI 与协议**：原生 OpenAI Function Calling、MCP `2025-03-26` Streamable HTTP（JSON-RPC 2.0）
- **评测与部署**：Pytest、Locust / asyncio 并发压测、Docker Compose、Nginx

---

## 快速开始（本地开发）

### 1. 配置大模型密钥（可选，启用 AI / Agent / MCP 演示需配置）

```bash
cp .env.local.example .env.local
# 在 .env.local 中填入你的 AI_API_BASE / AI_API_KEY / AI_MODEL（已加入 .gitignore）
```

### 2. 一键启动服务

```bash
docker compose -p ai-support-desk up -d --build db backend
```

首次启动初始化数据库表与默认管理员：

```bash
docker compose -p ai-support-desk exec backend alembic upgrade head
docker compose -p ai-support-desk exec backend python app/initial_data.py
```

访问入口：
- **Web 应用**：`http://localhost:8000`
- **交互式 Swagger API 文档**：`http://localhost:8000/docs`
- **标准 MCP 端点**：`POST http://localhost:8000/api/v1/mcp`（需携带 `Authorization: Bearer <JWT>`）

### 3. 体验外部 MCP Client + 大模型自然语言接入

```bash
# 纯 MCP 协议自检（握手 + 读取 tickets://summary + 动态发现 6 工具，不消耗额度）
docker compose -p ai-support-desk exec backend python scripts/mcp_client_demo.py --no-llm

# 完整自然语言演示（Client 通过 MCP 动态发现工具并驱动大模型自主排查工单）
docker compose -p ai-support-desk exec backend python scripts/mcp_client_demo.py
```

### 4. 运行自动化评测与并发压测

```bash
# 离线 38 条全量 Pytest（建议使用隔离测试库 app_test）
docker compose -p ai-support-desk run --rm \
  -e DATABASE_URL=postgresql://postgres:changethis@db:5432/app_test \
  backend pytest tests/api/routes/test_items.py tests/api/routes/test_agent.py \
  tests/api/routes/test_agent_robustness.py tests/api/routes/test_mcp.py -v

# 10 / 50 / 100 并发性能阶梯压测
docker compose -p ai-support-desk exec backend python scripts/benchmark_concurrency.py

# 6 场景真实大模型 Agent 准确率评测
docker compose -p ai-support-desk exec backend python scripts/eval_agent.py
```

---

## 生产环境部署（Linux + Nginx）

详见 [docs/deployment-guide.md](docs/deployment-guide.md)，核心命令：

```bash
docker compose -f compose.prod.yml -p ai-support-desk-prod up -d --build
```

---

## 项目目录与文档导航

```text
ai-support-desk/
├── backend/
│   ├── app/
│   │   ├── api/routes/          # REST API (items / agent / mcp / login / users)
│   │   ├── core/                # ai.py · ticket_tools.py · agent.py · mcp_server.py · db.py
│   │   └── models.py            # SQLModel 数据表与 API 契约模型
│   ├── perf/locustfile.py       # 标准 Locust 并发压测脚本
│   ├── scripts/                 # mcp_client_demo.py · eval_agent.py · benchmark_concurrency.py
│   └── tests/api/routes/        # 38 条 Pytest 自动化测试
├── frontend/src/
│   ├── client/                  # 类型安全 API 客户端 (ItemsService / AgentService)
│   ├── components/Items/        # ItemCommentsSheet.tsx · AgentAssistantSheet.tsx
│   └── routes/_layout/items.tsx # 工单管理主页面
├── deploy/nginx/nginx.conf      # 生产 Nginx 反向代理配置（含 AI/MCP 120s 超时）
├── compose.prod.yml             # 生产三层容器编排 (Nginx + FastAPI + PostgreSQL)
└── docs/
    ├── iteration-log.md         # Iter 0 ~ Iter 9 完整迭代记录
    ├── performance-report.md    # 自动化评测与 10/50/100 并发压测报告
    ├── deployment-guide.md      # Linux + Nginx 生产部署手册
    └── troubleshooting.md       # 12 个真实踩坑与排查实录
```
