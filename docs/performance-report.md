# ai-support-desk 自动化评测与性能压测报告（Iter 8）

> **测试日期**：2026-12-15  
> **代码分支**：`feat/eval-perf`  
> **系统定位**：基于大模型 Agent（原生 Function Calling）与 MCP 协议的智能工单处理系统

---

## 1. 测试环境与配置

| 组件 | 规格 / 配置 |
|---|---|
| 运行平台 | Windows + Docker Desktop (WSL2) |
| 后端服务 | FastAPI + SQLModel + Python 3.14.11（`fastapi run --workers 4`） |
| 数据库 | PostgreSQL 18.7（调优后 `max_connections=300`） |
| 数据库连接池 | SQLAlchemy QueuePool（最终调优：`pool_size=25`, `max_overflow=40`, `pool_timeout=10`, `pool_recycle=1800`） |
| 大模型配置 | `deepseek-v4-pro`（OpenAI 兼容 `/chat/completions`，分层超时 `connect=10s / read=90s`） |
| 压测流量配比 | 混合真实业务：45% 工单列表读 / 20% 评论详情读 / 20% MCP 只读调用 / 15% 工单创建-更新-删除写闭环 |

---

## 2. 离线自动化测试（Pytest 鲁棒性与安全验证）

测试命令（使用独立隔离测试库 `app_test`，零污染开发库）：

```powershell
docker compose -p ai-support-desk run --rm `
  -e DATABASE_URL=postgresql://postgres:changethis@db:5432/app_test `
  -v "${PWD}\backend\app\core:/app/backend/app/core" `
  -v "${PWD}\backend\app\api:/app/backend/app/api" `
  -v "${PWD}\backend\tests:/app/backend/tests" `
  backend pytest tests/api/routes/test_items.py tests/api/routes/test_agent.py tests/api/routes/test_agent_robustness.py tests/api/routes/test_mcp.py -v
```

| 测试模块 | 用例数 | 通过率 | 覆盖核心能力 |
|---|---:|---:|---|
| `test_items.py` | 21 | 100% | 工单 CRUD、组合筛选、评论子表、AI 草稿/分诊、PII 脱敏与角色匿名化 |
| `test_agent.py` | 5 | 100% | 多轮并发 Function Calling、方案 B 拦截不改库、人工确认落库、越权拦截、`max_steps` 熔断 |
| `test_agent_robustness.py` | 6 | 100% | 坏 JSON 参数、未知危险工具（`drop_database`）、非法 UUID/枚举/超长正文、普通用户 `/agent/run` 水平越权、`httpx` 超时/断连/`429` 统一降级 `502` |
| `test_mcp.py` | 6 | 100% | MCP 2025-03-26 握手与 `202` 通知、6 工具动态发现、只读脱敏、写工具 `confirm` 二次确认、未登录 `401` 与越权拦截、`tickets://summary` 资源与 JSON-RPC 错误码 |
| **合计** | **38** | **100%** | **38 passed in 2.71s** |

---

## 3. 真实大模型 Agent 自动化评测（`eval_agent.py`）

执行脚本：`backend/scripts/eval_agent.py`（针对运行中后端与真实 `deepseek-v4-pro` 模型，自动创建并清理 `[EVAL]` 临时测试工单）。

### 3.1 分场景评测明细

| 用例编号 | 评测场景 | 实际调用工具 | 调用次数 | 工具选择 | 任务执行 | 方案 B 写拦截 | 耗时 (s) | 备注 |
|---|---|---|---:|---|---|---|---:|---|
| TC-01 | 全局只读汇总 | `list_tickets` | 1 | PASS | PASS | PASS | 17.24 | `pending=0` |
| TC-02 | 单工单详情与评论排查 | `get_ticket`, `list_comments` | 2 | PASS | PASS | PASS | 29.81 | `pending=0` |
| TC-03 | 严重宕机优先级分诊 | `get_ticket`, `list_comments`, `update_priority` | 3 | PASS | PASS | PASS | 37.16 | `proposed_priority=urgent` |
| TC-04 | 客户排查回复起草 | `get_ticket`, `list_comments`, `add_comment` | 3 | PASS | PASS | PASS | 36.82 | `comments_proposed=1` |
| TC-05 | 工单状态流转（resolved） | `get_ticket`, `list_comments`, `update_status` | 3 | PASS | PASS | PASS | 34.42 | `proposed_status=resolved` |
| TC-06 | 不存在工单 ID 防幻觉 | `get_ticket`, `list_comments` | 2 | PASS | PASS | PASS | 19.64 | `pending=0`（拒绝盲目写库） |

### 3.2 核心评测指标汇总

- **工具选择正确率（Tool Selection Accuracy）**：**100.0%（6 / 6）**
- **任务执行成功率（Task Success Rate）**：**100.0%（6 / 6）**
- **方案 B 写拦截安全率（Write Guardrail Rate）**：**100.0%（6 / 6，人工确认前数据库 0 误改）**
- **平均单任务端到端耗时**：**29.18s**（平均触发 **2.33 次**工具调用）

---

## 4. 并发性能压测与瓶颈调优（10 / 50 / 100 并发）

压测脚本：`backend/scripts/benchmark_concurrency.py`（与 `backend/perf/locustfile.py` 采用完全一致的混合业务权重，每档位持续 15 秒，压测写数据自动回收）。

### 4.1 调优后最终性能表现（10 / 50 / 100 并发阶梯）

| 并发数 | 总请求数 | 吞吐量 (RPS) | 平均耗时 (ms) | P50 (ms) | P95 (ms) | P99 (ms) | 错误率 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| **10** | 4,751 | **316.2** | 31.6 | 30.8 | **45.6** | 51.3 | **0.00%** |
| **50** | 4,599 | **303.7** | 163.9 | 159.4 | **305.0** | 436.2 | **0.00%** |
| **100** | 4,406 | **288.2** | 340.6 | 328.9 | **627.8** | 970.4 | **0.00%** |

### 4.2 最高档位（100 并发）分接口明细

| 接口 | 请求数 | 吞吐量 (RPS) | 平均耗时 (ms) | P95 (ms) | 错误率 |
|---|---:|---:|---:|---:|---:|
| `GET /api/v1/items/` | 1,378 | 90.1 | 347.9 | 637.8 | **0.00%** |
| `POST /api/v1/mcp (read)` | 707 | 46.2 | 341.0 | 633.9 | **0.00%** |
| `GET /api/v1/items/{id}/comments` | 602 | 39.4 | 345.0 | 647.1 | **0.00%** |
| `POST /api/v1/items/` | 573 | 37.5 | 344.2 | 647.7 | **0.00%** |
| `PUT /api/v1/items/{id}` | 573 | 37.5 | 336.5 | 599.1 | **0.00%** |
| `DELETE /api/v1/items/{id}` | 573 | 37.5 | 318.9 | 561.7 | **0.00%** |

### 4.3 真实高并发瓶颈定位与两轮调优对比（100 并发）

压测过程中真实暴露并定位了 FastAPI + SQLAlchemy 的经典连接池饥饿死锁问题，通过两轮精细化调优彻底根治：

| 调优阶段 | 连接池配置（每 Worker） | PG `max_connections` | 100 并发 RPS | 100 并发 P50 | 100 并发 P95 | 100 并发错误率 | 根因与现象分析 |
|---|---|---:|---:|---:|---:|---:|---|
| **Baseline（默认）** | `5 + 10 = 15` | 100 | 3.3 | 30,072.9 ms | 30,082.7 ms | **100.00%** | AnyIO 同步线程池（40）> 连接池（15），40 线程阻塞等连接导致已持连接请求无法拿到线程执行 `session.close()`，形成 30s 饥饿死锁 |
| **第 1 轮调优** | `20 + 25 = 45` | 300 | 104.6 | 326.5 ms | 10,230.7 ms | 3.74% | 饥饿死锁解除，吞吐量提升 31×；但 HTTP/1.1 Keep-Alive 长连接在 4 个 Worker 间分配倾斜，单 Worker 瞬时超 45 连接触发 `pool_timeout=10s` |
| **第 2 轮（最终）** | `25 + 40 = 65` | 300 | **288.2** | **328.9 ms** | **627.8 ms** | **0.00%** | 单 Worker 可抗住 65% 的长连接倾斜峰值且 `4 × 65 = 260 < 300`，**吞吐量较基线提升 87.3×，P95 降低 97.9%，错误率清零** |

---

## 5. 总结与后续优化方向

1. **吞吐量边界洞察**：10 / 50 / 100 并发下系统总吞吐量稳定在 **288～316 RPS** 平台期，说明单机 4 Worker CPU 与 PostgreSQL I/O 已达到平稳线性饱和状态，且 100 并发下零报错、P95 控制在 628 ms 以内。
2. **线上扩展建议**：若生产环境需要支撑更高并发（如 500+），可在应用与 PostgreSQL 之间引入 **PgBouncer** 连接池复用，并将热点读接口升级为 `asyncpg` 全异步驱动或加 Redis 短期缓存。
