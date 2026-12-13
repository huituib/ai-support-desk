// ============================================================
// routes/_layout/items.tsx —— Items 列表管理页面
// ------------------------------------------------------------
// 文件路径即前端路由:放在 routes/_layout/ 下表示它套用登录后带侧边栏的
// 主框架(_layout.tsx),浏览器访问 http://localhost:5173/items 即渲染本页。
// 对应后端接口:GET /api/v1/items/?skip=0&limit=100 (backend/app/api/routes/items.py)
// ============================================================

import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { Search } from "lucide-react"
import { Suspense } from "react"

import { ItemsService } from "@/client"
import { DataTable } from "@/components/Common/DataTable"
import AddItem from "@/components/Items/AddItem"
import { columns } from "@/components/Items/columns"
import PendingItems from "@/components/Pending/PendingItems"

// ── ① 定义拉取 Items 列表的请求配置 ──────────────────────────
// * ItemsService.readItems 来自 OpenAPI 自动生成的客户端(src/client/sdk.gen.ts)
// * query: { skip: 0, limit: 100 } 会拼成 URL 查询参数 ?skip=0&limit=100
// * 后端返回 { data: ItemPublic[], count: number };这里的 .data 是 Axios 解包后的响应体
// * queryKey: ["items"] 是缓存名,新建/修改/删除 Item 后使它失效就能自动重新拉取列表
function getItemsQueryOptions() {
  return {
    queryFn: async () =>
      (await ItemsService.readItems({ query: { skip: 0, limit: 100 } })).data,
    queryKey: ["items"],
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
function ItemsTableContent() {
  // useSuspenseQuery 会在数据还没回来时把渲染"挂起",交由外层 <Suspense> 显示加载骨架屏;
  // 等后端返回后,这里的 items 一定已经有值(结构为 { data: [...], count: N })。
  const { data: items } = useSuspenseQuery(getItemsQueryOptions())

  // 空状态:当前用户还没有任何 Item 时展示友好提示,而不是空白表格
  if (items.data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center text-center py-12">
        <div className="rounded-full bg-muted p-4 mb-4">
          <Search className="h-8 w-8 text-muted-foreground" />
        </div>
        <h3 className="text-lg font-semibold">You don't have any items yet</h3>
        <p className="text-muted-foreground">Add a new item to get started</p>
      </div>
    )
  }

  // 有数据时:把表头列定义(columns)和后端返回的数组(items.data)传给通用表格组件
  return <DataTable columns={columns} data={items.data} />
}

// ── ④ 用 Suspense 包裹表格,负责"加载中"的占位动画 ────────────
// 请求还在路上时先展示 <PendingItems /> 骨架屏,拿到数据后再切换成 <ItemsTableContent />。
function ItemsTable() {
  return (
    <Suspense fallback={<PendingItems />}>
      <ItemsTableContent />
    </Suspense>
  )
}

// ── ⑤ 页面顶层布局:标题区 + 新建弹窗按钮 + 数据表格 ──────────
function Items() {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Items</h1>
          <p className="text-muted-foreground">Create and manage your items</p>
        </div>
        {/* 点击弹出新建 Item 表单对话框,提交时调用 POST /api/v1/items/ */}
        <AddItem />
      </div>
      <ItemsTable />
    </div>
  )
}
