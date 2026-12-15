// ============================================================
// routes/_layout/items.tsx —— Items 列表管理页面
// ------------------------------------------------------------
// 文件路径即前端路由:放在 routes/_layout/ 下表示它套用登录后带侧边栏的
// 主框架(_layout.tsx),浏览器访问 http://localhost:5173/items 即渲染本页。
// 对应后端接口:GET /api/v1/items/?skip=0&limit=100&status=... (backend/app/api/routes/items.py)
// ============================================================

import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { Search } from "lucide-react"
import { Suspense, useState } from "react"

import { type ItemPriority, ItemsService, type ItemStatus } from "@/client"
import { DataTable } from "@/components/Common/DataTable"
import AddItem from "@/components/Items/AddItem"
import { AgentAssistantSheet } from "@/components/Items/AgentAssistantSheet"
import {
  columns,
  ITEM_PRIORITY_OPTIONS,
  ITEM_STATUS_OPTIONS,
} from "@/components/Items/columns"
import PendingItems from "@/components/Pending/PendingItems"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

type StatusFilter = ItemStatus | "all"
type PriorityFilter = ItemPriority | "all"

// ── ① 定义拉取 Items 列表的请求配置 ──────────────────────────
// * status / priority 为 "all" 时传 undefined(查全部);否则拼 ?status=...&priority=...
// * queryKey 带上 statusFilter 与 priorityFilter:切换任一下拉框即自动重拉对应组合;
//   写操作里 invalidateQueries({ queryKey: ["items"] }) 按前缀匹配,会自动刷新所有组合缓存!
function getItemsQueryOptions(
  statusFilter: StatusFilter,
  priorityFilter: PriorityFilter,
) {
  return {
    queryFn: async () =>
      (
        await ItemsService.readItems({
          query: {
            skip: 0,
            limit: 100,
            status: statusFilter === "all" ? undefined : statusFilter,
            priority: priorityFilter === "all" ? undefined : priorityFilter,
          },
        })
      ).data,
    queryKey: ["items", statusFilter, priorityFilter],
  }
}

// ── ② 注册前端路由与网页标题 ─────────────────────────────────
// TanStack Router 规定文件路径 "/_layout/items" 与此处字符串一一对应,
// 命中 /items 时渲染下面的 Items 组件,并把浏览器标签页标题设为 "Items - FastAPI Template"。
export const Route = createFileRoute("/_layout/items")({
  component: Items,
  head: () => ({
    meta: [
      {
        title: "Items - FastAPI Template",
      },
    ],
  }),
})

// ── ③ 真正发请求并渲染表格内容的组件 ─────────────────────────
function ItemsTableContent({
  statusFilter,
  priorityFilter,
}: {
  statusFilter: StatusFilter
  priorityFilter: PriorityFilter
}) {
  // useSuspenseQuery 会在数据还没回来时把渲染"挂起",交由外层 <Suspense> 显示加载骨架屏;
  // 等后端返回后,这里的 items 一定已经有值(结构为 { data: [...], count: N })。
  const { data: items } = useSuspenseQuery(
    getItemsQueryOptions(statusFilter, priorityFilter),
  )

  const hasFilter = statusFilter !== "all" || priorityFilter !== "all"

  // 空状态:当前用户还没有任何 Item 或筛选结果为空时展示友好提示
  if (items.data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center text-center py-12">
        <div className="rounded-full bg-muted p-4 mb-4">
          <Search className="h-8 w-8 text-muted-foreground" />
        </div>
        <h3 className="text-lg font-semibold">
          {!hasFilter
            ? "You don't have any items yet"
            : "No items match these filters"}
        </h3>
        <p className="text-muted-foreground">
          {!hasFilter
            ? "Add a new item to get started"
            : "Try adjusting the status or priority filter"}
        </p>
      </div>
    )
  }

  // 有数据时:把表头列定义(columns)和后端返回的数组(items.data)传给通用表格组件
  return <DataTable columns={columns} data={items.data} />
}

// ── ④ 用 Suspense 包裹表格,负责"加载中"的占位动画 ────────────
// 请求还在路上时先展示 <PendingItems /> 骨架屏,拿到数据后再切换成 <ItemsTableContent />。
function ItemsTable({
  statusFilter,
  priorityFilter,
}: {
  statusFilter: StatusFilter
  priorityFilter: PriorityFilter
}) {
  return (
    <Suspense fallback={<PendingItems />}>
      <ItemsTableContent
        statusFilter={statusFilter}
        priorityFilter={priorityFilter}
      />
    </Suspense>
  )
}

// ── ⑤ 页面顶层布局:标题区 + 状态/优先级组合筛选 + 新建弹窗按钮 + 数据表格
function Items() {
  // 前端状态:记录当前选中的状态与优先级筛选条件,默认都是 "all"(查看全部)
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all")
  const [priorityFilter, setPriorityFilter] = useState<PriorityFilter>("all")

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Items</h1>
          <p className="text-muted-foreground">Create and manage your items</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {/* 按工单状态筛选 */}
          <Select
            value={statusFilter}
            onValueChange={(value) => setStatusFilter(value as StatusFilter)}
          >
            <SelectTrigger className="w-[150px]" aria-label="Filter by status">
              <SelectValue placeholder="All Statuses" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All Statuses</SelectItem>
              {ITEM_STATUS_OPTIONS.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          {/* 按工单优先级筛选(可与状态自由组合) */}
          <Select
            value={priorityFilter}
            onValueChange={(value) =>
              setPriorityFilter(value as PriorityFilter)
            }
          >
            <SelectTrigger
              className="w-[150px]"
              aria-label="Filter by priority"
            >
              <SelectValue placeholder="All Priorities" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All Priorities</SelectItem>
              {ITEM_PRIORITY_OPTIONS.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          {/* 全局智能客服 Agent 控制台(跨工单分析与人工审批执行) */}
          <AgentAssistantSheet />

          {/* 点击弹出新建 Item 表单对话框,提交时调用 POST /api/v1/items/ */}
          <AddItem />
        </div>
      </div>
      <ItemsTable statusFilter={statusFilter} priorityFilter={priorityFilter} />
    </div>
  )
}
