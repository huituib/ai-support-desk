// ============================================================
// main.tsx —— React 前端应用的总入口(相当于后端的 backend/app/main.py)
// ------------------------------------------------------------
// 浏览器打开网页后最先执行本文件,按顺序完成 4 件全局初始化:
//   ① 配置 API 请求客户端(后端地址 baseURL + 自动携带 JWT Token)
//   ② 创建 React Query 缓存管理器 & 挂载全局 401/403 掉线拦截器
//   ③ 用自动生成的 routeTree 初始化前端路由系统(TanStack Router)
//   ④ 把整棵 React 应用树挂载到 index.html 的 <div id="root"> 上
// ============================================================

import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query"
import { createRouter, RouterProvider } from "@tanstack/react-router"
import { AxiosError } from "axios"
import { StrictMode } from "react"
import ReactDOM from "react-dom/client"
import { client } from "./client/client.gen"
import { ThemeProvider } from "./components/theme-provider"
import { Toaster } from "./components/ui/sonner"
import "./index.css"
import { routeTree } from "./routeTree.gen"

// ── ① 配置自动生成的 API 客户端(前端版 "Swagger Authorize") ────
// * baseURL:开发时读环境变量 VITE_API_URL(如 http://localhost:8000);
//   生产打包后由 FastAPI 同域托管,空字符串 "" 表示直接请求当前域名。
// * auth:每次发需要认证的请求前动态调用,从浏览器 localStorage 取出
//   access_token,底层会自动拼成请求头 Authorization: Bearer <token>。
client.setConfig({
  baseURL: import.meta.env.VITE_API_URL ?? "",
  auth: () => localStorage.getItem("access_token") || "",
})

// ── ② 全局鉴权错误拦截器 & React Query 缓存客户端 ─────────────
// 只要任意接口返回 401(未认证/过期)或 403(凭证无效/无权限),
// 立刻清掉本地可能失效的 token,并强制跳转到 /login 重新登录。
const handleApiError = (error: Error) => {
  if (
    error instanceof AxiosError &&
    [401, 403].includes(error.response?.status ?? 0)
  ) {
    localStorage.removeItem("access_token")
    window.location.href = "/login"
  }
}

// QueryClient 是 TanStack Query 的核心大脑,统一管理接口请求缓存与刷新:
// * queryCache    监控所有"读请求"(useQuery,对应 GET)的全局错误
// * mutationCache 监控所有"写请求"(useMutation,对应 POST/PUT/DELETE)的全局错误
const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: handleApiError,
  }),
  mutationCache: new MutationCache({
    onError: handleApiError,
  }),
})

// ── ③ 初始化前端路由(文件即路由) ──────────────────────────────
// routeTree 由构建插件扫描 src/routes/ 自动生成在 routeTree.gen.ts(勿手改)。
const router = createRouter({ routeTree })
// TypeScript 类型声明增强:把本项目路由表注册给 TanStack Router,
// 这样写 navigate({ to: "/items" }) 时能获得自动补全和路径拼写检查。
declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router
  }
}

// ── ④ 挂载并渲染整个 React 应用 ───────────────────────────────
// 找到 index.html 里的 #root 节点,从外到内套上各层全局能力(Provider):
// * StrictMode          React 开发期严格模式,帮助提前暴露潜在副作用 Bug
// * ThemeProvider       深浅色主题管理(默认暗色,用户偏好存在 localStorage)
// * QueryClientProvider 让全站所有页面/组件都能使用上面的 queryClient 发请求
// * RouterProvider      根据当前浏览器 URL 渲染对应页面(/login、/items 等)
// * Toaster             全局消息提示条容器(显示操作成功/报错的 Toast 弹窗)
ReactDOM.createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider defaultTheme="dark" storageKey="vite-ui-theme">
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
        <Toaster richColors closeButton />
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
