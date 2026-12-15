# 项目迭代记录（Iteration Log）

记录 `ai-support-desk` 从模板初始化到逐步演进为 AI 客服工单系统的每一次代码与结构修改。

---

## Iter 0 — 项目初始化与本地环境打通

- **日期**：2026-11-30 ~ 2026-12-01
- **分支**：`master` → `chore/initial-setup`
- **提交**：`240f0e7`（模板基线）→ `1d12ce5`
- **修改内容**：
  - 克隆官方 Full Stack FastAPI Template 作为项目基线。
  - 新增 `docs/setup-notes.md`，记录 Windows + Docker Desktop + WSL2 启动本地 PostgreSQL 与健康检查验收过程。
- **验证状态**：✅ PostgreSQL 容器 `Healthy`，`psql` 查询返回 `app`；后端 `/docs` 与基础 `items` CRUD 已在 Swagger 跑通。

---

## Iter 1 — 源码精读与核心文件中文注释

- **日期**：2026-12-11
- **分支**：`feat/tickets`
- **提交**：`16815af`
- **修改文件（仅补充中文注释，无行为变更）**：
  - 后端：
    - `backend/app/models.py`
    - `backend/app/api/deps.py`
    - `backend/app/api/routes/login.py`
    - `backend/app/api/routes/items.py`
  - 前端：
    - `frontend/src/main.tsx`
    - `frontend/src/hooks/useAuth.ts`
    - `frontend/src/routes/_layout/items.tsx`
- **修改目的**：梳理全栈认证（JWT + `localStorage` + `deps.py`）与 `Items` 增删改查完整链路，为后续工单功能迭代建立清晰参照。

---

## Iter 2 — 最小工单化（MVP）：为 `Item` 增加 `status` 状态字段

- **日期**：2026-12-13
- **分支**：`feat/tickets`
- **提交**：`e3a4bb9`
- **修改目的**：将原本只有 `title` / `description` 的模板 `Item` 升级为带生命周期状态的最小工单，并走通「改模型 → Alembic 迁移 → 改接口 → Swagger 验收」完整闭环。
- **修改明细**：
  1. `backend/app/models.py`
     - 新增状态枚举 `ItemStatus(StrEnum)`，限定合法值为：`open`、`in_progress`、`resolved`、`closed`。
     - `ItemBase` 新增 `status: ItemStatus = Field(default=ItemStatus.OPEN)`，使 `ItemCreate`（默认 `open`，兼容旧调用）和 `ItemPublic`（响应自动携带 `status`）同步生效。
     - `ItemUpdate` 新增可选字段 `status: ItemStatus | None = None`，支持通过 `PUT /api/v1/items/{id}` 仅更新状态。
     - `Item` 表模型覆盖 `status` 列定义：`VARCHAR(32)`、`nullable=False`、`server_default="open"`、`index=True`（避免 PG 原生 ENUM 迁移痛点，并保证库中已有旧数据自动回填为 `"open"`）。
  2. `backend/app/api/routes/items.py`
     - `read_items`（`GET /api/v1/items/`）新增可选查询参数 `status: ItemStatus | None = None`。
     - 当传入 `status` 时，`count_statement`（总条数）与 `statement`（当前页数据）同步追加 `.where(Item.status == status)`，保证筛选后的分页总数准确。
  3. `backend/app/alembic/versions/da3dea26a6e8_add_status_to_item.py`（自动生成）
     - `upgrade()`：为 `item` 表新增 `status` 列（`VARCHAR(32)`、`server_default='open'`、`nullable=False`）并建立索引 `ix_item_status`。
     - `downgrade()`：删除索引并移除 `status` 列。
- **待完成验收项**：
  - [x] 使用 Alembic 生成迁移脚本：`da3dea26a6e8_add_status_to_item.py`
  - [x] 执行迁移更新数据库：`fe56fa70289e -> da3dea26a6e8` 成功
  - [x] 重启后端并在 Swagger `/docs` 验证：新建默认 `open`、按 `?status=open` 筛选、局部更新状态为 `resolved`、传非法状态触发 `422`（4 项全部通过）
  - [x] 提交并推送至 `feat/tickets`（`e3a4bb9`；后续补齐 `status` 的 Pytest 自动化测试）

---

## Iter 3 — 前端同步：工单 `status` 标签展示、下拉筛选与编辑弹窗

- **日期**：2026-12-13
- **分支**：`feat/tickets`
- **提交**：`68346b5`
- **修改目的**：打通 `status` 字段的前后端全栈闭环，在网页界面直接展示状态、按状态筛选、以及在编辑弹窗修改状态。
- **修改明细**：
  1. `frontend/src/client/types.gen.ts` & `frontend/src/client/index.ts`
     - 补充 `ItemStatus` 联合类型（`'open' | 'in_progress' | 'resolved' | 'closed'`），并在 `ItemCreate`、`ItemPublic`、`ItemUpdate` 和 `itemsReadItemsData.query` 中同步 `status` 字段。
  2. `frontend/src/components/Items/columns.tsx`
     - 新增统一的 `ITEM_STATUS_CONFIG` / `ITEM_STATUS_OPTIONS` 配置（配色与展示文案），并在表格 `Title` 列后新增彩色 `Status` `<Badge>` 列。
  3. `frontend/src/routes/_layout/items.tsx`
     - 新增 `statusFilter` 状态与顶部 `<Select>` 筛选下拉框（支持 `All Statuses` 与 4 种状态）；
     - 将 `statusFilter` 纳入 `queryKey: ["items", statusFilter]` 并传入 `ItemsService.readItems({ query: { status } })`，切换筛选自动请求后端，写操作仍按前缀 `["items"]` 自动刷新全部缓存。
  4. `frontend/src/components/Items/EditItem.tsx`
     - 在 Zod 校验和编辑弹窗表单中新增 `status` `<Select>` 下拉框，提交时通过 `PUT /api/v1/items/{id}` 更新状态。
- **待完成验收项**：
  - [x] 执行 `docker compose -p ai-support-desk up -d --build backend`（前端 `tsc` + `vite build` 零报错通过）
  - [x] 打开 `http://localhost:8000/items` 验收：表格显示彩色状态标签、编辑弹窗可下拉修改状态并实时刷新、顶部筛选框可按状态过滤（全部通过）
  - [x] 提交并推送至 `feat/tickets`（`68346b5`，已同步至 `origin/feat/tickets`）

---

## Iter 3.5 — 补齐 `status` 后端 Pytest 自动化测试 & 隔离测试库 `app_test`

- **日期**：2026-12-13
- **分支**：`feat/tickets`
- **提交**：`f21127c`
- **修改目的**：将 `status` 的 4 项手工 Swagger 验收固化为自动化测试，并通过独立测试库 `app_test` 隔离测试与开发数据，避免 `conftest.py` 清空开发库 `app`。
- **修改明细**：
  1. `backend/tests/api/routes/test_items.py`
     - `test_create_item` 补充断言默认 `status == "open"`；
     - 新增 `test_update_item_status_only`（验证局部更新不清空原标题与描述）；
     - 新增 `test_read_items_filter_by_status`（验证 `?status=resolved` 精准筛选）；
     - 新增 `test_update_item_invalid_status`（验证非法状态值返回 `422`）。
  2. 本地 PostgreSQL 新建专用测试库 `app_test`，通过 `-e DATABASE_URL=.../app_test` 隔离运行迁移与 `pytest`。
- **验证状态**：✅ `pytest tests/api/routes/test_items.py -v` **14 passed in 2.24s**（开发库 `app` 数据毫发无损）。

---

## Iter 4A（后端）— 工单优先级 `priority` + 一对多评论子表 `Comment`

- **日期**：2026-12-14
- **分支**：`feat/tickets`
- **提交**：`135f093`
- **修改目的**：让工单支持轻重缓急分级（`priority`）与多轮回复对话（一对多 `comment` 子表 + 嵌套 REST 路由），为前端对话抽屉和 Iter 5 AI 自动回复打地基。
- **修改明细**：
  1. `backend/app/models.py`
     - 新增 `ItemPriority(StrEnum)`（`low` / `medium` / `high` / `urgent`），在 `ItemBase` / `ItemUpdate` / `Item` 表新增 `priority`（`VARCHAR(16)`、`server_default="medium"`、建索引）。
     - 新建一对多子表 `Comment`（`comment` 表）：含 `item_id -> item.id`（`CASCADE`）、`author_id -> user.id`（`CASCADE`）、`content`（1～2000 字）、`created_at`，并配套 `CommentBase` / `CommentCreate` / `CommentPublic`（含 `author_email`）/ `CommentsPublic`。
  2. `backend/app/api/routes/items.py`
     - 抽出公共权限检查助手 `_get_authorized_item`（复用 `404` + `403` 防水平越权）。
     - `GET /api/v1/items/` 新增 `priority` 查询参数，支持 `?status=...&priority=...` 组合筛选。
     - 新增嵌套路由 `GET /api/v1/items/{id}/comments`（SQL `JOIN` 联查作者邮箱、按时间正序）与 `POST /api/v1/items/{id}/comments`（后端注入 `item_id` 与 `author_id`）。
  3. `backend/app/alembic/versions/e7021645ea5d_add_priority_and_comments_table.py`（自动生成）
     - 创建 `comment` 表及索引，为 `item` 表新增 `priority` 列及索引。
  4. `backend/tests/conftest.py` & `backend/tests/api/routes/test_items.py`
     - 测试清理先删 `Comment` 再删 `Item`/`User`；新增 3 条优先级组合筛选、评论读写及防越权测试。
- **验证状态**：✅ 开发库 `app` 与测试库 `app_test` 均成功升至 `e7021645ea5d`；`pytest tests/api/routes/test_items.py -v` **17 passed in 1.59s**。

---

## Iter 4A（前端）— 优先级标签、组合筛选与工单评论对话抽屉

- **日期**：2026-12-14
- **分支**：`feat/tickets` → 已 Fast-Forward 合并回 `master`
- **提交**：`c4ce7a8`
- **修改目的**：打通 `priority` 与 `Comment` 的前后端全栈闭环，在网页里实现优先级管理、多条件筛选和侧边抽屉对话回复。
- **修改明细**：
  1. `frontend/src/client/types.gen.ts`、`sdk.gen.ts`、`index.ts`
     - 同步 `ItemPriority`、`CommentCreate` / `CommentPublic` / `CommentsPublic` 类型及 `ItemsService.readItemComments` / `createItemComment` 方法。
  2. `frontend/src/components/Items/constants.ts`（新建）
     - 集中管理 `Status` 与 `Priority` 的展示文案和配色配置，避免多组件重复写死与循环依赖。
  3. `frontend/src/components/Items/ItemCommentsSheet.tsx`（新建）
     - 侧边滑出抽屉：按需加载（`enabled: isOpen`）当前工单对话记录，支持提交新回复并通过 `invalidateQueries(["item-comments", item.id])` 实时刷新。
  4. `frontend/src/components/Items/columns.tsx` & `frontend/src/routes/_layout/items.tsx`
     - 表格新增彩色 `Priority` 标签列与每行评论抽屉入口图标；顶部新增 `All Priorities` 筛选并与 `All Statuses` 组合联动（`queryKey: ["items", statusFilter, priorityFilter]`）。
  5. `frontend/src/components/Items/AddItem.tsx` & `EditItem.tsx`
     - 新建与编辑弹窗新增 `Priority` 下拉选择框与 Zod 校验。
- **待完成验收项**：
  - [x] 执行 `docker compose -p ai-support-desk up -d --build backend`（前端 `tsc` + `vite build` 零报错通过）
  - [x] 打开 `http://localhost:8000/items` 验收：新建高优工单、双条件组合筛选、点击评论气泡在右侧抽屉里发送并实时查看多轮回复（全部通过）
  - [x] 提交并推送至 `feat/tickets`（`c4ce7a8`），并已通过 Fast-Forward 合并至 `master` 且同步到 `origin/master`

---

## 阶段性里程碑 — 工单核心系统合入 `master`

- **日期**：2026-12-14
- **主分支状态**：`master` 与 `origin/master` 均已快进合并至 `c4ce7a8`（包含 `chore/initial-setup` 与 `feat/tickets` 全部 8 次提交，历史笔直无冲突）。
- **当前已上线完整能力**：用户注册/登录（JWT）、工单 CRUD、状态 `status` 与优先级 `priority` 枚举及双条件组合筛选、一对多评论子表 `Comment` 与右侧对话抽屉、独立测试库 `app_test`（17 条 Pytest 全绿）。

---

## Iter 5（后端）— 接入真实大模型：AI 建议回复草稿 + 智能定优先级

- **日期**：2026-12-14
- **分支**：`feat/ai-assistant`
- **提交**：`8cc0c37`（与 Iter 5 前端合并提交）
- **修改目的**：基于项目自带 `httpx` 对接 OpenAI 兼容协议（支持 DeepSeek / 通义千问 / 智谱 / OpenAI / Gemini），在工单体系上接入 AI 客服辅助能力，并通过 `.env.local` 保障真实密钥不进 Git。
- **修改明细**：
  1. `.gitignore`、`.env.local.example`、`compose.yml`、`backend/app/core/config.py`
     - 将 `.env.local` 加入 `.gitignore`，新增配置示例与可选 `env_file` 注入（`AI_API_BASE` / `AI_API_KEY` / `AI_MODEL` / `AI_HTTP_PROXY`）。
  2. `backend/app/core/ai.py`（新建）
     - 封装通用 `/chat/completions` 调用、工单与历史评论上下文拼装、`generate_reply_draft()`、带 Markdown 代码块剥离容错的 `triage_ticket_priority()`，以及 `AINotConfiguredError`（503）/ `AIServiceError`（502）异常分层。
  3. `backend/app/models.py` & `backend/app/api/routes/items.py`
     - 新增 `AIReplyDraftPublic`、`AITriagePublic`（不改表结构，无需新迁移）；
     - 新增 `POST /api/v1/items/{id}/ai-reply` 与 `POST /api/v1/items/{id}/ai-triage`（均复用 `_get_authorized_item` 防水平越权）。
  4. `backend/tests/api/routes/test_items.py`
     - 使用 `pytest.MonkeyPatch` 新增 3 条不消耗真实额度的 AI 测试（正常返回 + 代码块 JSON 解析、未配置返 `503`、无权限 `403` 与上游故障 `502`）。
- **验证状态**：✅ `pytest tests/api/routes/test_items.py -v` **20 passed in 2.44s**；Swagger `/docs` 真大模型实测 `ai-reply` 与 `ai-triage` 均返回成功。

---

## Iter 5（前端）— 抽屉内置 AI 回复草稿与智能分诊一键采纳

- **日期**：2026-12-14
- **分支**：`feat/ai-assistant`
- **提交**：`8cc0c37`
- **修改目的**：将后端 AI 能力融入工单对话抽屉，实现“人在回路”的客服建议回复草稿与智能优先级分诊一键采纳。
- **修改明细**：
  1. `frontend/src/client/types.gen.ts`、`sdk.gen.ts`、`index.ts`
     - 同步 `AIReplyDraftPublic`、`AITriagePublic` 及 `ItemsService.generateItemAiReply` / `triageItemPriority`。
  2. `frontend/src/components/Items/ItemCommentsSheet.tsx`
     - 顶部新增 **✨ AI Triage** 按钮与建议卡片：展示 AI 推荐的彩色优先级标签、一句话理由，并提供 **Apply** 按钮一键调 `PUT /items/{id}` 采纳并自动刷新表格；
     - 底部新增 **✨ AI Draft** 按钮：点击调 `POST /items/{id}/ai-reply` 生成客服草稿填入输入框，人工审阅编辑后再点 **Send Reply** 落库。
- **待完成验收项**：
  - [x] 执行 `docker compose -p ai-support-desk up -d --build backend`（前端 `tsc` + `vite build` 零报错通过）
  - [x] 打开 `http://localhost:8000/items` 验收：**✨ AI Draft** 生成草稿并人工发送、**✨ AI Triage** 展示理由并点 **Apply** 更新优先级（全部通过）
  - [x] 提交推送 `feat/ai-assistant`（`8cc0c37`，已同步至 `origin/feat/ai-assistant`，`.env.local` 安全排除）

---

## Iter 5.1 — AI 上下文隐私脱敏加固（PII Masking）

- **日期**：2026-12-15
- **分支**：`feat/ai-assistant`
- **修改目的**：避免将用户真实账号邮箱，以及工单/评论正文里可能出现的邮箱、手机号、身份证号、API Key 发送给外部大模型。
- **修改明细**：
  1. `backend/app/core/ai.py`
     - `_build_ticket_context()` 用 `[客户]` / `[客服]` 角色标签替换原 `author_email`，彻底不再外发发言人邮箱与 UUID；
     - 新增 `_redact_pii()` 正则脱敏函数，对标题、描述和评论正文自动遮蔽密钥（`[SECRET]`）、邮箱（`[EMAIL]`）、18 位身份证号（`[ID_CARD]`）与 11 位手机号（`[PHONE]`）。
  2. `backend/tests/api/routes/test_items.py`
     - 新增 `test_ai_context_redacts_pii_and_emails`，拦截发往 `_chat_completion` 的真实 Prompt，断言所有隐私信息均已剔除并替换为占位符。
- **待完成验收项**：
  - [x] 运行 `pytest tests/api/routes/test_items.py -v` 确认 **21 passed**（已通过并热同步 `ai.py` 至运行中容器）
  - [x] 提交并同步至 `feat/ai-assistant`（`0d9b9ea`）

---

## Iter 6（后端）— 原生 Python Function Calling 工单处理 Agent（方案 B）

- **日期**：2026-12-15
- **分支**：`feat/agent`
- **修改目的**：不依赖重型黑盒框架，基于原生 Python + `httpx` + OpenAI Function Calling 手写多轮决策工单 Agent，实现读写分离、工具调用轨迹可观测、最大轮数熔断与人工确认执行机制，同时把 6 个工具抽为公共层供 Iter 7 MCP 直接复用。
- **修改明细**：
  1. `backend/app/core/ai.py`
     - 新增 `chat_completion_raw(messages, tools=...)` 返回完整 `choices[0].message`（含 `tool_calls`），并公开 `redact_pii()`。
  2. `backend/app/core/ticket_tools.py`（新建，Agent 与 MCP 共用）
     - 实现 3 个只读工具（`get_ticket` / `list_comments` / `list_tickets`，统一权限隔离 + PII 脱敏）与 3 个写工具（`update_priority` / `update_status` / `add_comment`）；
     - 实现写操作预检摘要 `validate_and_summarize_write_action()` 与 OpenAI JSON Schema 菜单 `AGENT_TOOL_SCHEMAS`。
  3. `backend/app/core/agent.py`（新建）
     - `run_ticket_agent()`：多轮 Function Calling 决策循环（`max_steps` 防死循环、记录每步工具与耗时 `duration_ms`、拦截写工具进 `pending_actions`）；
     - `execute_confirmed_actions()`：人工确认后二次校验权限与参数再落库执行。
  4. `backend/app/models.py`、`backend/app/api/routes/agent.py`（新建）、`backend/app/api/main.py`
     - 新增并挂载 `POST /api/v1/agent/run` 与 `POST /api/v1/agent/execute`。
  5. `backend/tests/api/routes/test_agent.py`（新建）
     - 新增 5 条 Agent 测试，覆盖多轮并发工具调用 + 隐私脱敏 + 方案 B 不提前改库、人工确认落库、普通用户越权拦截、`max_steps` 熔断及 `503`/`502` 异常。
- **验证状态**：✅ Pytest 全套通过；Swagger 真大模型实测多轮自主调用 `get_ticket` / `list_comments` / `list_tickets`，精准拦截 `update_priority` / `update_status` / `add_comment` 进入 `pending_actions`，并实测 `POST /api/v1/agent/execute` 成功落库更新真实工单。

---

## Iter 6（前端）— AI Agent 控制台与人工确认审批抽屉

- **日期**：2026-12-15
- **分支**：`feat/agent`
- **修改目的**：把后端「方案 B（只读自动查 + 写操作人工确认）」的 Agent 能力完整接入网页，支持全局跨工单分析与单工单聚焦处理，直观展示工具调用轨迹并支持勾选审批一键落库。
- **修改明细**：
  1. `frontend/src/client/types.gen.ts`、`sdk.gen.ts`、`index.ts`
     - 同步 `AgentRunRequest` / `AgentRunResponse` / `AgentToolStep` / `AgentPendingAction` / `AgentExecuteRequest` / `AgentExecuteResponse` 等类型及 `AgentService.runAgent`、`AgentService.executeAgentActions`。
  2. `frontend/src/components/Items/AgentAssistantSheet.tsx`（新建）
     - 支持**全局模式**（不传 `item`）与**单工单聚焦模式**（传入 `item`，透传 `ticket_id`），内置快捷指令模板；
     - 展示 Agent 分析结论（含 `reached_max_steps` 熔断提醒）、可折叠的**工具调用轨迹 `steps`**（轮次、工具名、读写/拦截状态徽章、耗时 `ms`、参数与返回预览）；
     - 展示**待人工确认写操作清单 `pending_actions`**（支持逐项勾选/全选、预览客服回复完整草稿），点击 **确认执行所选操作** 调 `POST /api/v1/agent/execute` 落库，完成后展示逐条回执并自动失效 `["items"]` 与 `["item-comments"]` 缓存实现无刷新更新。
  3. `frontend/src/routes/_layout/items.tsx`、`frontend/src/components/Items/columns.tsx`
     - 在列表页顶部工具栏挂载全局 **🤖 AI Agent** 按钮；
     - 在每张工单行的操作区（评论图标旁）挂载单工单 **🤖** 快捷入口。
  4. `backend/app/core/config.py`、`backend/app/core/ai.py`（联调优化）
     - 新增 `AI_TIMEOUT_SECONDS = 90.0`，将 `httpx` 超时改为分层配置（`connect=10s / read=90s`），解决 `deepseek-v4-pro` 多工具汇总生成超过 30 秒被截断的问题。
- **待完成验收项**：
  - [x] 执行 `docker compose -p ai-support-desk up -d --build backend`（校验 TypeScript `tsc` + Vite 打包通过）
  - [x] 打开 `http://localhost:8000/items` 验收全局 Agent 查询 + 单工单 Agent 审批执行与自动刷新（两项场景均通过）
  - [x] 切出并提交推送 `feat/agent` 分支至 GitHub

---

## Iter 7 — 标准 MCP Server（Streamable HTTP）与外部 MCP Client 接入

- **日期**：2026-12-15
- **分支**：`feat/mcp`
- **修改目的**：将工单系统的 6 个业务工具和实时统计资源按标准 **MCP（Model Context Protocol 2025-03-26 / JSON-RPC 2.0）** 协议对外开放，使任意 MCP 客户端无需硬编码接口即可动态发现并安全调用工单系统。
- **修改明细**：
  1. `backend/app/core/mcp_server.py`（新建）
     - 实现标准 MCP JSON-RPC 2.0 分发层：`initialize`、`notifications/initialized`、`ping`、`tools/list`、`tools/call`、`resources/list`、`resources/read`（暴露 `tickets://summary` 实时工单统计资源）；
     - 100% 复用 `core/ticket_tools.py`（单一事实来源），动态将 `AGENT_TOOL_SCHEMAS` 转为 MCP 工具定义与 `annotations`（`readOnlyHint` 等）；
     - 延续方案 B 安全理念：所有 MCP 写工具自动注入 `confirm: bool = false` 安全锁，默认只返回预检摘要不改库，显式传 `confirm=true` 才真正落库。
  2. `backend/app/api/routes/mcp.py`（新建）、`backend/app/api/main.py`
     - 挂载 `POST /api/v1/mcp` Streamable HTTP 端点，强制绑定 `CurrentUser`（Bearer JWT 认证与数据归属权隔离），支持无 `id` 通知返回 `202 Accepted` 与 `MCP-Protocol-Version` 响应头。
  3. `backend/scripts/mcp_client_demo.py`（新建）
     - 零额外依赖的标准 MCP Client + DeepSeek 自然语言演示脚本：支持 `--no-llm` 纯协议验证模式和完整自然语言自主调用 MCP 工具模式。
  4. `backend/tests/api/routes/test_mcp.py`（新建）
     - 新增 6 条自动化测试，覆盖 MCP 握手与通知、6 工具动态发现、只读+PII 脱敏、写工具 `confirm` 二次确认、未登录 `401` 与普通用户越权拦截、Resource 读取及 JSON-RPC 错误码。
- **待完成验收项**：
  - [x] 切出 `feat/mcp` 分支并运行隔离库 Pytest：`pytest tests/api/routes/test_mcp.py -v`
  - [x] 运行 `mcp_client_demo.py`（真实 MCP 握手 + `resources/read` + `tools/list` 动态发现 6 工具 + DeepSeek 多轮 `tools/call` 汇总未处理工单，实测一次跑通）
  - [x] 提交并推送 `feat/mcp` 分支至 GitHub

---

## Iter 8 — 自动化评测、10/50/100 并发性能压测与连接池死锁调优

- **日期**：2026-12-15
- **分支**：`feat/eval-perf`
- **修改目的**：建立完整的离线鲁棒性测试、真实大模型 Agent 评测基准与多档位并发性能压测体系，发现并根治高并发瓶颈，形成具备真实量化数据的性能评测报告。
- **修改明细**：
  1. `backend/tests/api/routes/test_agent_robustness.py`（新建）
     - 新增 6 条异常与安全专项测试：坏 JSON 参数、未知危险工具名、非法 UUID/枚举/超长正文、普通用户 `/agent/run` 水平越权拦截，以及底层 `httpx` 超时 / 断连 / `429` 限流统一降级 `502`。
  2. `backend/scripts/eval_agent.py`（新建）
     - 面向真实 `deepseek-v4-pro` 模型的 6 场景端到端 Agent 评测脚本（自动建并清理 `[EVAL]` 工单），量化输出工具选择正确率、任务执行成功率、方案 B 拦截安全率与耗时。
  3. `backend/perf/locustfile.py`（新建）与 `backend/scripts/benchmark_concurrency.py`（新建）
     - 提供标准 Locust 压测脚本与同配比原生 Python 3.14 `asyncio + httpx` 10/50/100 并发阶梯压测器（45% 列表读 / 20% 评论读 / 20% MCP 读 / 15% 完整写闭环）。
  4. `backend/app/core/db.py`、`compose.yml`（压测驱动的高并发调优）
     - 压测 100 并发暴露 AnyIO 40 线程池 vs SQLAlchemy 默认 15 连接池饥饿死锁（错误率 100%，P95 30.08s）；
     - 经两轮调优将 SQLAlchemy 连接池升级为 `pool_size=25, max_overflow=40, pool_timeout=10, pool_recycle=1800`，并将 PostgreSQL `max_connections` 提升至 `300`，100 并发吞吐量从 `3.3 RPS` 提升至 **`288.2 RPS`**，P95 从 `30,082 ms` 降至 **`627.8 ms`**，错误率从 `100%` 降至 **`0.00%`**。
  5. `docs/performance-report.md`（新建）与 `docs/troubleshooting.md`（新增第 12 条死锁排错记录）。
- **验证状态**：
  - ✅ 离线 Pytest：**38 passed in 2.71s**（100% 通过）
  - ✅ 真实大模型 Agent 评测：工具选择正确率 **100%（6/6）**、任务成功率 **100%（6/6）**、方案 B 写拦截安全率 **100%（6/6）**、平均耗时 **29.18s**
  - ✅ 并发压测：10 并发 **316.2 RPS / P95 45.6ms / 0%**、50 并发 **303.7 RPS / P95 305.0ms / 0%**、100 并发 **288.2 RPS / P95 627.8ms / 0%**
- **待完成验收项**：
  - [x] 提交并推送 `feat/eval-perf` 分支至 GitHub

---

## Iter 9 — 生产部署架构（Nginx + Docker Compose）与项目主页/架构图完善

- **日期**：2026-12-15
- **分支**：`chore/deploy-and-docs`
- **修改目的**：补齐面向 Linux 服务器的 Nginx 三层生产部署架构，并将 GitHub 仓库主页升级为包含系统架构图、方案 B 时序图与真实量化评测数据的专业门面。
- **修改明细**：
  1. `deploy/nginx/nginx.conf`（新建）
     - 配置生产级 Nginx 反向代理：统一收口 80/443、隐藏后端与数据库端口、开启 Gzip 与基础安全响应头、为 `/api/v1/agent/` 与 `/api/v1/mcp` 单独放宽 `proxy_read_timeout 120s` 防止大模型推理报 504，并附 HTTPS 证书模板。
  2. `compose.prod.yml`（新建）
     - 编排 `nginx + backend (4 Workers) + db (max_connections=300)` 三层生产架构，私有网桥隔离内部端口，支持通过 `NGINX_HTTP_PORT` 在本地 Docker Desktop 无冲突演练。
  3. `docs/deployment-guide.md`（新建）
     - 编写 Linux 服务器从零上线步骤、强密钥校验、Alembic 初始化、HTTPS 配置、数据库备份及本机演练命令。
  4. `README.md`（重写）
     - 全面替换为项目正式中文门面，内嵌 Mermaid 系统架构图与方案 B Agent 人在回路时序图，汇总 Iter 8 实测量化数据与快速启动/MCP 演示指南。
- **待完成验收项**：
  - [ ] （可选）在本地 Docker Desktop 启动 `compose.prod.yml`（`8088` 端口）实测验证 `Nginx → FastAPI → PostgreSQL` 三层代理链路
  - [ ] （可选）补充 `docs/resume-and-interview.md`（简历描述 + 演示视频分镜 + 面试深挖问答）
  - [x] 将所有分支（`feat/ai-assistant` → `feat/agent` → `feat/mcp` → `feat/eval-perf` → `chore/deploy-and-docs`）整洁快进合入 `master` 并推送 GitHub

---

## 迭代记录模板（后续每次修改直接复制追加）

```markdown
## Iter N — <本次迭代一句话标题>

- **日期**：YYYY-MM-DD
- **分支**：`<branch-name>`
- **修改目的**：<为什么要做这次改动>
- **修改明细**：
  1. `<文件路径>`：<改了什么、为什么这样改>
- **数据库迁移**：无 / `<迁移脚本文件名>`
- **验证状态**：✅ / ⏳ <验证方式与结果>
```
