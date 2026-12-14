// ============================================================
// components/Items/ItemCommentsSheet.tsx —— 工单回复对话 & AI 助手抽屉
// ------------------------------------------------------------
// 点击表格中某张工单的评论图标即可从右侧滑出本抽屉:
//   * 仅在打开抽屉(enabled: isOpen)时请求 GET /api/v1/items/{id}/comments
//   * 顶部提供「AI Triage」按钮:调用 POST /items/{id}/ai-triage 推荐优先级与理由,
//     并支持「Apply」一键调用 PUT /items/{id} 采纳更新
//   * 底部提供「AI Draft」按钮:调用 POST /items/{id}/ai-reply 生成客服草稿
//     直接填入输入框(人在回路:人工审核修改后再点 Send Reply 落库)
// ============================================================

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Check, MessageSquare, Send, Sparkles } from "lucide-react"
import { type FormEvent, useState } from "react"

import {
  type AITriagePublic,
  type ItemPriority,
  type ItemPublic,
  ItemsService,
  type ItemStatus,
} from "@/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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

interface ItemCommentsSheetProps {
  item: ItemPublic
}

export function ItemCommentsSheet({ item }: ItemCommentsSheetProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [content, setContent] = useState("")
  const [triageResult, setTriageResult] = useState<AITriagePublic | null>(null)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const status: ItemStatus = item.status ?? "open"
  const priority: ItemPriority = item.priority ?? "medium"
  const statusConfig = ITEM_STATUS_CONFIG[status]
  const priorityConfig = ITEM_PRIORITY_CONFIG[priority]

  // ── ① 拉取当前工单的评论列表(按需加载:仅抽屉打开时才请求后端) ──
  const { data: commentsData, isLoading } = useQuery({
    queryKey: ["item-comments", item.id],
    queryFn: async () =>
      (await ItemsService.readItemComments({ path: { id: item.id } })).data,
    enabled: isOpen,
  })

  // ── ② 发表新评论(POST /api/v1/items/{id}/comments) ─────────────
  const replyMutation = useMutation({
    mutationFn: (text: string) =>
      ItemsService.createItemComment({
        path: { id: item.id },
        body: { content: text },
      }),
    onSuccess: () => {
      setContent("")
      showSuccessToast("Reply posted")
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["item-comments", item.id] })
    },
  })

  // ── ③ AI 生成客服回复草稿(只填入输入框,由人工审核后再发送) ──────
  const aiReplyMutation = useMutation({
    mutationFn: async () =>
      (await ItemsService.generateItemAiReply({ path: { id: item.id } })).data,
    onSuccess: (data) => {
      setContent(data.draft)
      showSuccessToast("AI draft generated — review and edit before sending")
    },
    onError: handleError.bind(showErrorToast),
  })

  // ── ④ AI 智能分诊推荐优先级(返回推荐值与一句话理由) ────────────
  const aiTriageMutation = useMutation({
    mutationFn: async () =>
      (await ItemsService.triageItemPriority({ path: { id: item.id } })).data,
    onSuccess: (data) => {
      setTriageResult(data)
    },
    onError: handleError.bind(showErrorToast),
  })

  // ── ⑤ 一键采纳 AI 推荐的优先级(调用 PUT /items/{id} 局部更新) ──
  const applyPriorityMutation = useMutation({
    mutationFn: (newPriority: ItemPriority) =>
      ItemsService.updateItem({
        path: { id: item.id },
        body: { priority: newPriority },
      }),
    onSuccess: () => {
      setTriageResult(null)
      showSuccessToast("Priority updated")
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["items"] })
    },
  })

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    const trimmed = content.trim()
    if (!trimmed) return
    replyMutation.mutate(trimmed)
  }

  const handleOpenChange = (open: boolean) => {
    setIsOpen(open)
    if (!open) {
      setTriageResult(null)
    }
  }

  const comments = commentsData?.data ?? []
  const suggestedConfig = triageResult
    ? ITEM_PRIORITY_CONFIG[triageResult.suggested_priority]
    : null

  return (
    <Sheet open={isOpen} onOpenChange={handleOpenChange}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="View comments">
          <MessageSquare className="size-4" />
        </Button>
      </SheetTrigger>
      <SheetContent className="flex flex-col sm:max-w-lg">
        <SheetHeader className="border-b pb-4">
          <div className="flex flex-wrap items-center justify-between gap-2 pr-6">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="outline" className={statusConfig.className}>
                {statusConfig.label}
              </Badge>
              <Badge variant="outline" className={priorityConfig.className}>
                {priorityConfig.label}
              </Badge>
            </div>
            <LoadingButton
              type="button"
              variant="outline"
              size="sm"
              loading={aiTriageMutation.isPending}
              onClick={() => aiTriageMutation.mutate()}
            >
              <Sparkles className="size-3.5" />
              AI Triage
            </LoadingButton>
          </div>
          <SheetTitle className="text-left">{item.title}</SheetTitle>
          <SheetDescription className="text-left">
            {item.description || "No description"}
          </SheetDescription>

          {/* AI 分诊结果建议卡片:展示推荐优先级、理由与一键采纳按钮 */}
          {triageResult && suggestedConfig && (
            <div className="mt-2 rounded-lg border bg-muted/50 p-3 text-left space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-medium">
                  <Sparkles className="size-3.5 text-primary" />
                  <span>Suggested Priority:</span>
                  <Badge
                    variant="outline"
                    className={suggestedConfig.className}
                  >
                    {suggestedConfig.label}
                  </Badge>
                </div>
                {triageResult.suggested_priority !== priority ? (
                  <LoadingButton
                    type="button"
                    size="sm"
                    loading={applyPriorityMutation.isPending}
                    onClick={() =>
                      applyPriorityMutation.mutate(
                        triageResult.suggested_priority,
                      )
                    }
                  >
                    <Check className="size-3.5" />
                    Apply
                  </LoadingButton>
                ) : (
                  <span className="text-xs text-muted-foreground">
                    Already applied
                  </span>
                )}
              </div>
              <p className="text-xs text-muted-foreground">
                {triageResult.reason}
              </p>
            </div>
          )}
        </SheetHeader>

        {/* 中部:评论对话列表(可独立滚动) */}
        <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
          {isLoading ? (
            <p className="text-sm text-muted-foreground text-center py-8">
              Loading comments...
            </p>
          ) : comments.length === 0 ? (
            <p className="text-sm text-muted-foreground text-center py-8">
              No comments yet. Send the first reply below.
            </p>
          ) : (
            comments.map((comment) => (
              <div
                key={comment.id}
                className="rounded-lg border bg-muted/40 p-3 space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                  <span className="font-medium text-foreground truncate">
                    {comment.author_email || comment.author_id}
                  </span>
                  {comment.created_at && (
                    <span className="shrink-0">
                      {new Date(comment.created_at).toLocaleString()}
                    </span>
                  )}
                </div>
                <p className="text-sm whitespace-pre-wrap break-words">
                  {comment.content}
                </p>
              </div>
            ))
          )}
        </div>

        {/* 底部:AI 草稿按钮 + 发表新回复表单 */}
        <form onSubmit={handleSubmit} className="border-t p-4 space-y-2">
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Write a reply or click AI Draft..."
            rows={4}
            maxLength={2000}
            className="border-input placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 dark:bg-input/30 flex w-full rounded-md border bg-transparent px-3 py-2 text-sm shadow-xs outline-none focus-visible:ring-[3px] disabled:cursor-not-allowed disabled:opacity-50 resize-none"
          />
          <div className="flex items-center justify-between gap-2">
            <LoadingButton
              type="button"
              variant="outline"
              size="sm"
              loading={aiReplyMutation.isPending}
              disabled={replyMutation.isPending}
              onClick={() => aiReplyMutation.mutate()}
            >
              <Sparkles className="size-3.5" />
              AI Draft
            </LoadingButton>
            <LoadingButton
              type="submit"
              size="sm"
              loading={replyMutation.isPending}
              disabled={!content.trim() || aiReplyMutation.isPending}
            >
              <Send className="size-3.5" />
              Send Reply
            </LoadingButton>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}
