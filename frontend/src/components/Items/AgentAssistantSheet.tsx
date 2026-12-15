// ============================================================
// components/Items/AgentAssistantSheet.tsx —— 工单 AI Agent 控制台抽屉
// ------------------------------------------------------------
// 支持两种使用模式(通过是否传入 item 属性区分):
//   1. 全局模式(items.tsx 顶部「AI Agent」按钮):
//      不传 item,Agent 可跨所有工单检索、汇总、排优先级。
//   2. 单工单模式(columns.tsx 每行操作区机器人图标):
//      传入 item,自动向后端透传 ticket_id 聚焦当前工单。
//
// 严格落地「方案 B(人在回路)」两段式闭环:
//   Step A: POST /api/v1/agent/run     -> Agent 自动调用只读工具分析,
//                                         写操作被拦截进 pending_actions
//   Step B: POST /api/v1/agent/execute -> 人工勾选审批后一键落库,
//                                         并自动失效 React Query 缓存刷新页面
// ============================================================

import { useMutation, useQueryClient } from "@tanstack/react-query"
import {
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Play,
  ShieldAlert,
  Sparkles,
  Wrench,
  XCircle,
} from "lucide-react"
import { type FormEvent, useState } from "react"

import {
  type AgentActionResult,
  type AgentPendingAction,
  type AgentRunResponse,
  AgentService,
  type AgentToolStep,
  type ItemPriority,
  type ItemPublic,
  type ItemStatus,
} from "@/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"
import { ITEM_PRIORITY_CONFIG, ITEM_STATUS_CONFIG } from "./constants"

interface AgentAssistantSheetProps {
  /** 传入则聚焦单张工单;省略则为全局工单台 Agent */
  item?: ItemPublic
}

const GLOBAL_PRESETS = [
  "汇总所有待处理工单，找出最紧急的问题并给出处理建议",
  "列出所有高优先级或紧急工单，并检查哪些还没有客服回复",
]

const TICKET_PRESETS = [
  "请全面分析这张工单的严重程度和历史评论，如有必要请建议调整优先级和状态，并起草一条专业客服回复",
  "查询这张工单的完整详情和历史评论，总结当前进展并告诉我下一步该做什么",
]

const WRITE_TOOL_LABEL: Record<AgentPendingAction["tool"], string> = {
  update_priority: "修改优先级",
  update_status: "修改状态",
  add_comment: "发送客服回复",
}

function getStepStatusBadge(step: AgentToolStep): {
  label: string
  className: string
} {
  if (step.status === "ok") {
    return {
      label: "只读已执行",
      className:
        "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
    }
  }
  if (step.status === "pending_confirmation") {
    return {
      label: "写操作已拦截",
      className:
        "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400",
    }
  }
  return {
    label: "执行异常",
    className:
      "border-destructive/40 bg-destructive/10 text-destructive",
  }
}

export function AgentAssistantSheet({ item }: AgentAssistantSheetProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [prompt, setPrompt] = useState("")
  const [runResult, setRunResult] = useState<AgentRunResponse | null>(null)
  const [selectedIndices, setSelectedIndices] = useState<Set<number>>(
    () => new Set(),
  )
  const [executionResults, setExecutionResults] = useState<
    AgentActionResult[] | null
  >(null)
  const [showSteps, setShowSteps] = useState(true)

  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const isTicketMode = Boolean(item)
  const presets = isTicketMode ? TICKET_PRESETS : GLOBAL_PRESETS
  const status: ItemStatus = item?.status ?? "open"
  const priority: ItemPriority = item?.priority ?? "medium"
  const statusConfig = ITEM_STATUS_CONFIG[status]
  const priorityConfig = ITEM_PRIORITY_CONFIG[priority]

  // ── ① 调用 Agent 分析并生成待确认操作(POST /api/v1/agent/run) ──
  const runMutation = useMutation({
    mutationFn: async (userPrompt: string) =>
      (
        await AgentService.runAgent({
          body: {
            prompt: userPrompt,
            ticket_id: item?.id ?? null,
          },
        })
      ).data,
    onSuccess: (data) => {
      setRunResult(data)
      setExecutionResults(null)
      // 默认勾选全部建议操作,人工可按需取消勾选
      setSelectedIndices(new Set(data.pending_actions.map((_, idx) => idx)))
      if (data.pending_actions.length > 0) {
        showSuccessToast(
          `Agent 分析完成，生成 ${data.pending_actions.length} 项待确认操作`,
        )
      } else {
        showSuccessToast("Agent 分析完成")
      }
    },
    onError: handleError.bind(showErrorToast),
  })

  // ── ② 执行人工批准的写操作(POST /api/v1/agent/execute) ────────
  const executeMutation = useMutation({
    mutationFn: async (actions: AgentPendingAction[]) =>
      (
        await AgentService.executeAgentActions({
          body: { actions },
        })
      ).data,
    onSuccess: (data) => {
      setExecutionResults(data.results)
      const succeeded = data.results.filter((r) => r.success).length
      const failed = data.results.length - succeeded
      if (failed === 0) {
        showSuccessToast(`已成功执行 ${succeeded} 项工单操作`)
      } else {
        showErrorToast(
          `执行完成：成功 ${succeeded} 项，失败 ${failed} 项，请查看下方详情`,
        )
      }
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      // 写操作落库后刷新工单列表与所有评论缓存,页面无需手动 F5
      queryClient.invalidateQueries({ queryKey: ["items"] })
      queryClient.invalidateQueries({ queryKey: ["item-comments"] })
    },
  })

  const handleRunSubmit = (e: FormEvent) => {
    e.preventDefault()
    const trimmed = prompt.trim()
    if (!trimmed) return
    runMutation.mutate(trimmed)
  }

  const toggleActionIndex = (idx: number) => {
    setSelectedIndices((prev) => {
      const next = new Set(prev)
      if (next.has(idx)) {
        next.delete(idx)
      } else {
        next.add(idx)
      }
      return next
    })
  }

  const handleToggleAll = () => {
    if (!runResult) return
    if (selectedIndices.size === runResult.pending_actions.length) {
      setSelectedIndices(new Set())
    } else {
      setSelectedIndices(
        new Set(runResult.pending_actions.map((_, idx) => idx)),
      )
    }
  }

  const handleConfirmExecute = () => {
    if (!runResult) return
    const approved = runResult.pending_actions.filter((_, idx) =>
      selectedIndices.has(idx),
    )
    if (approved.length === 0) return
    executeMutation.mutate(approved)
  }

  const handleOpenChange = (open: boolean) => {
    setIsOpen(open)
    if (!open && !runMutation.isPending && !executeMutation.isPending) {
      setRunResult(null)
      setExecutionResults(null)
      setSelectedIndices(new Set())
    }
  }

  const pendingActions = runResult?.pending_actions ?? []
  const hasExecuted = executionResults !== null

  return (
    <Sheet open={isOpen} onOpenChange={handleOpenChange}>
      <SheetTrigger asChild>
        {isTicketMode ? (
          <Button
            variant="ghost"
            size="icon"
            aria-label="Run AI Agent for this ticket"
            title="AI Agent 处理此工单"
          >
            <Bot className="size-4" />
          </Button>
        ) : (
          <Button variant="outline">
            <Bot className="size-4" />
            AI Agent
          </Button>
        )}
      </SheetTrigger>

      <SheetContent className="flex flex-col sm:max-w-xl">
        {/* 顶部标题区:区分全局 Agent 与单工单聚焦 Agent */}
        <SheetHeader className="border-b pb-4">
          <div className="flex items-center gap-2 pr-6">
            <Bot className="size-5 text-primary shrink-0" />
            <SheetTitle className="text-left">
              {isTicketMode ? "工单 AI Agent 助手" : "智能客服 Agent 控制台"}
            </SheetTitle>
          </div>
          <SheetDescription className="text-left">
            Agent 会自动调用只读工具排查信息；所有修改操作均会拦截，待您勾选确认后才写入数据库。
          </SheetDescription>

          {item && (
            <div className="mt-2 rounded-lg border bg-muted/40 p-2.5 text-left space-y-1.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant="outline" className={statusConfig.className}>
                  {statusConfig.label}
                </Badge>
                <Badge variant="outline" className={priorityConfig.className}>
                  {priorityConfig.label}
                </Badge>
                <span className="text-xs font-medium text-foreground truncate">
                  {item.title}
                </span>
              </div>
              {item.description && (
                <p className="text-xs text-muted-foreground line-clamp-2">
                  {item.description}
                </p>
              )}
            </div>
          )}
        </SheetHeader>

        {/* 指令输入区 + 快捷模板按钮 */}
        <form onSubmit={handleRunSubmit} className="border-b px-4 py-3 space-y-2.5">
          <div className="flex flex-wrap gap-1.5">
            {presets.map((preset) => (
              <button
                key={preset}
                type="button"
                disabled={runMutation.isPending}
                onClick={() => setPrompt(preset)}
                className="text-xs rounded-full border bg-muted/40 hover:bg-muted px-2.5 py-1 text-left text-muted-foreground hover:text-foreground transition-colors disabled:opacity-50"
              >
                <Sparkles className="inline size-3 mr-1 text-primary" />
                {preset}
              </button>
            ))}
          </div>

          <textarea
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder={
              isTicketMode
                ? "输入自然语言指令，例如：分析工单严重程度，调整优先级并起草回复..."
                : "输入自然语言指令，例如：帮我查一下所有未处理工单并找出最紧急的..."
            }
            rows={3}
            maxLength={2000}
            disabled={runMutation.isPending}
            className="border-input placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 dark:bg-input/30 flex w-full rounded-md border bg-transparent px-3 py-2 text-sm shadow-xs outline-none focus-visible:ring-[3px] disabled:cursor-not-allowed disabled:opacity-50 resize-none"
          />

          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-muted-foreground">
              {runMutation.isPending
                ? "Agent 正在思考并调用工具，请稍候..."
                : "方案 B：只读自动查 · 写操作需审批"}
            </span>
            <LoadingButton
              type="submit"
              size="sm"
              loading={runMutation.isPending}
              disabled={!prompt.trim() || executeMutation.isPending}
            >
              <Play className="size-3.5" />
              运行 Agent
            </LoadingButton>
          </div>
        </form>

        {/* 主内容区(可独立滚动):分析结论 + 待审批写操作 + 工具调用轨迹 */}
        <div className="flex-1 overflow-y-auto px-4 py-3 space-y-4">
          {!runResult && !runMutation.isPending && (
            <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground space-y-1">
              <p className="font-medium text-foreground">
                选择上方快捷指令或输入任意任务
              </p>
              <p className="text-xs">
                Agent 将自主决定调用查询工单、查询历史评论等工具，并在下方实时展示执行轨迹与审批清单。
              </p>
            </div>
          )}

          {runResult && (
            <>
              {/* 区块 1: Agent 总结与建议 */}
              <section className="rounded-lg border bg-card p-3.5 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-sm font-semibold">
                    <Bot className="size-4 text-primary" />
                    <span>Agent 分析结论</span>
                  </div>
                  {runResult.reached_max_steps && (
                    <Badge
                      variant="outline"
                      className="border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400"
                    >
                      已达最大轮数上限
                    </Badge>
                  )}
                </div>
                <p className="text-sm whitespace-pre-wrap break-words leading-relaxed">
                  {runResult.summary}
                </p>
              </section>

              {/* 区块 2: 待人工确认的写操作清单(方案 B 核心护栏) */}
              {pendingActions.length > 0 && (
                <section className="rounded-lg border border-amber-500/40 bg-amber-500/5 p-3.5 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 text-sm font-semibold">
                      <ShieldAlert className="size-4 text-amber-600 dark:text-amber-400" />
                      <span>
                        待人工确认的写操作（{pendingActions.length} 项）
                      </span>
                    </div>
                    {!hasExecuted && (
                      <button
                        type="button"
                        onClick={handleToggleAll}
                        className="text-xs text-primary hover:underline"
                      >
                        {selectedIndices.size === pendingActions.length
                          ? "取消全选"
                          : "全选"}
                      </button>
                    )}
                  </div>

                  <div className="space-y-2">
                    {pendingActions.map((action, idx) => {
                      const isChecked = selectedIndices.has(idx)
                      const commentContent =
                        action.tool === "add_comment" &&
                        typeof action.arguments.content === "string"
                          ? action.arguments.content
                          : null

                      return (
                        <div
                          key={`${action.tool}-${idx}`}
                          className="rounded-md border bg-background p-2.5 space-y-2"
                        >
                          <div className="flex items-start gap-2.5">
                            <Checkbox
                              id={`agent-action-${idx}`}
                              checked={isChecked}
                              disabled={
                                hasExecuted || executeMutation.isPending
                              }
                              onCheckedChange={() => toggleActionIndex(idx)}
                              className="mt-0.5"
                            />
                            <label
                              htmlFor={`agent-action-${idx}`}
                              className="flex-1 space-y-1 cursor-pointer text-sm"
                            >
                              <div className="flex flex-wrap items-center gap-1.5">
                                <Badge variant="secondary" className="text-xs">
                                  {WRITE_TOOL_LABEL[action.tool]}
                                </Badge>
                                <span className="font-mono text-xs text-muted-foreground">
                                  {action.tool}
                                </span>
                              </div>
                              <p className="text-xs text-foreground leading-relaxed">
                                {action.summary}
                              </p>
                            </label>
                          </div>

                          {/* 发送回复类操作额外展示完整草稿内容,便于人工逐字审核 */}
                          {commentContent && (
                            <div className="ml-6 rounded border bg-muted/40 p-2 text-xs whitespace-pre-wrap break-words text-muted-foreground">
                              {commentContent}
                            </div>
                          )}
                        </div>
                      )
                    })}
                  </div>

                  {/* 执行按钮或执行回执 */}
                  {!hasExecuted ? (
                    <div className="flex items-center justify-between gap-2 pt-1">
                      <span className="text-xs text-muted-foreground">
                        已勾选 {selectedIndices.size} / {pendingActions.length}{" "}
                        项操作
                      </span>
                      <LoadingButton
                        type="button"
                        size="sm"
                        loading={executeMutation.isPending}
                        disabled={
                          selectedIndices.size === 0 || runMutation.isPending
                        }
                        onClick={handleConfirmExecute}
                      >
                        <CheckCircle2 className="size-3.5" />
                        确认执行所选操作（{selectedIndices.size}）
                      </LoadingButton>
                    </div>
                  ) : (
                    <div className="rounded-md border bg-background p-2.5 space-y-1.5">
                      <p className="text-xs font-semibold text-foreground">
                        执行结果回执（页面数据已自动刷新）：
                      </p>
                      {executionResults.map((res, idx) => (
                        <div
                          key={`${res.tool}-result-${idx}`}
                          className="flex items-start gap-2 text-xs"
                        >
                          {res.success ? (
                            <CheckCircle2 className="size-3.5 text-emerald-600 shrink-0 mt-0.5" />
                          ) : (
                            <XCircle className="size-3.5 text-destructive shrink-0 mt-0.5" />
                          )}
                          <span className="font-mono text-muted-foreground shrink-0">
                            {res.tool}
                          </span>
                          <span className="text-foreground break-words">
                            {res.detail}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              )}

              {/* 区块 3: 工具调用轨迹(可折叠,透明展示 Function Calling 过程) */}
              <section className="rounded-lg border bg-muted/20 p-3 space-y-2">
                <button
                  type="button"
                  onClick={() => setShowSteps((prev) => !prev)}
                  className="flex w-full items-center justify-between text-xs font-semibold text-foreground"
                >
                  <span className="flex items-center gap-1.5">
                    <Wrench className="size-3.5 text-muted-foreground" />
                    工具调用轨迹（{runResult.steps.length} 次调用）
                  </span>
                  {showSteps ? (
                    <ChevronDown className="size-4 text-muted-foreground" />
                  ) : (
                    <ChevronRight className="size-4 text-muted-foreground" />
                  )}
                </button>

                {showSteps && (
                  <div className="space-y-2 pt-1">
                    {runResult.steps.length === 0 ? (
                      <p className="text-xs text-muted-foreground">
                        本次任务未调用任何外部工具。
                      </p>
                    ) : (
                      runResult.steps.map((step, idx) => {
                        const statusBadge = getStepStatusBadge(step)
                        return (
                          <div
                            key={`${step.step}-${step.tool}-${idx}`}
                            className="rounded-md border bg-background p-2.5 text-xs space-y-1.5"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <Badge variant="outline" className="text-[11px]">
                                  第 {step.step} 轮
                                </Badge>
                                <span className="font-mono font-semibold text-foreground">
                                  {step.tool}
                                </span>
                                <Badge
                                  variant="outline"
                                  className={`text-[11px] ${statusBadge.className}`}
                                >
                                  {statusBadge.label}
                                </Badge>
                              </div>
                              <span className="font-mono text-[11px] text-muted-foreground">
                                {step.duration_ms} ms
                              </span>
                            </div>

                            <div className="font-mono text-[11px] text-muted-foreground break-all">
                              参数：{JSON.stringify(step.arguments)}
                            </div>
                            <div className="text-[11px] text-muted-foreground line-clamp-2 break-all">
                              返回：{step.result_preview}
                            </div>
                          </div>
                        )
                      })
                    )}
                  </div>
                )}
              </section>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
