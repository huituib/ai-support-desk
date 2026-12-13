// ============================================================
// useAuth.ts —— 前端认证与登录态管理 Hook
// ------------------------------------------------------------
// 集中封装和后端 login.py / users.py 对接的所有认证操作,供各页面复用:
//   * isLoggedIn()    通过检查 localStorage 里有没有 access_token 判断是否登录
//   * user            自动请求 GET /api/v1/users/me 获取当前登录用户信息
//   * signUpMutation  注册(POST /api/v1/users/signup)
//   * loginMutation   登录换 JWT(POST /api/v1/login/access-token)并存入 localStorage
//   * logout()        清除本地 token 并跳回 /login
// ============================================================

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"

import {
  type Body_login_login_access_token as AccessToken,
  LoginService,
  type UserPublic,
  type UserRegister,
  UsersService,
} from "@/client"
import { handleError } from "@/utils"
import useCustomToast from "./useCustomToast"

// 快速判断本地是否存有登录凭证(纯前端检查,不发网络请求;
// token 是否真的有效或过期,由后端收到请求时通过 deps.py 验证)。
const isLoggedIn = () => {
  return localStorage.getItem("access_token") !== null
}

const useAuth = () => {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { showErrorToast } = useCustomToast()

  // ── ① 获取当前登录用户信息(对应后端 GET /api/v1/users/me) ────
  // * queryKey: ["currentUser"] 是 React Query 里的缓存名
  // * enabled: isLoggedIn() 只有在本地存在 token 时才真正发请求,避免未登录时白白触发 401
  const { data: user } = useQuery<UserPublic | null, Error>({
    queryKey: ["currentUser"],
    queryFn: async () => (await UsersService.readUserMe()).data,
    enabled: isLoggedIn(),
  })

  // ── ② 用户注册(对应后端 POST /api/v1/users/signup) ──────────
  // useMutation 用来管理"写操作"(注册/登录/新建/删除等),
  // 自带加载中状态与成功/失败回调。
  const signUpMutation = useMutation({
    mutationFn: (data: UserRegister) =>
      UsersService.registerUser({ body: data }),
    onSuccess: () => {
      // 注册成功后自动跳转到登录页
      navigate({ to: "/login" })
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      // 无论成功或失败,都让 ["users"] 缓存失效,确保管理员用户列表能刷新出新数据
      queryClient.invalidateQueries({ queryKey: ["users"] })
    },
  })

  // ── ③ 用户登录(对应后端 POST /api/v1/login/access-token) ────
  // 表单提交 username(邮箱) + password → 拿到后端签发的 JWT → 存进浏览器 localStorage。
  // 存入后,main.tsx 里配的 client.auth 会自动在后续每次请求头上附上 Bearer <token>。
  const login = async (data: AccessToken) => {
    const response = await LoginService.loginAccessToken({
      body: data,
    })
    localStorage.setItem("access_token", response.data.access_token)
  }

  const loginMutation = useMutation({
    mutationFn: login,
    onSuccess: () => {
      // 登录成功后跳转到首页仪表盘
      navigate({ to: "/" })
    },
    onError: handleError.bind(showErrorToast),
  })

  // ── ④ 退出登录 ──────────────────────────────────────────────
  // 因为 JWT 是无状态的,退出登录只需把浏览器本地存的 token 删掉并跳回 /login,
  // 不需要专门发请求通知后端。
  const logout = () => {
    localStorage.removeItem("access_token")
    navigate({ to: "/login" })
  }

  // 把认证相关的状态与方法暴露给调用这个 Hook 的组件使用
  return {
    signUpMutation,
    loginMutation,
    logout,
    user,
  }
}

export { isLoggedIn }
export default useAuth
