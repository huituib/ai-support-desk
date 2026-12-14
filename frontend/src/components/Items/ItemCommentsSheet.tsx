// ============================================================
// components/Items/ItemCommentsSheet.tsx —— 工单回复对话侧边抽屉
// ------------------------------------------------------------
// 点击表格中某张工单的评论图标即可从右侧滑出本抽屉:
//   * 仅在打开抽屉(enabled: isOpen)时请求 GET /api/v1/items/{id}/comments
//   * 按时间正序展示所有回复(发言人邮箱 + 时间 + 内容)
//   * 底部表单调用 POST /api/v1/items/{id}/comments 发送新回复,
//     成功后使 ["item-comments", item.id] 缓存失效并自动刷新对话列表
// ============================================================

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { MessageSquare, Send } from "lucide-react"
import { type FormEvent, useState } from "react"

import {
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
  const mutation = useMutation({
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

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    const trimmed = content.trim()
    if (!trimmed) return
    mutation.mutate(trimmed)
  }

  const comments = commentsData?.data ?? []

  return (
    <Sheet open={isOpen} onOpenChange={setIsOpen}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="View comments">
          <MessageSquare className="size-4" />
        </Button>
      </SheetTrigger>
      <SheetContent className="flex flex-col sm:max-w-lg">
        <SheetHeader className="border-b pb-4">
          <div className="flex flex-wrap items-center gap-2 pr-6">
            <Badge variant="outline" className={statusConfig.className}>
              {statusConfig.label}
            </Badge>
            <Badge variant="outline" className={priorityConfig.className}>
              {priorityConfig.label}
            </Badge>
          </div>
          <SheetTitle className="text-left">{item.title}</SheetTitle>
          <SheetDescription className="text-left">
            {item.description || "No description"}
          </SheetDescription>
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

        {/* 底部:发表新回复表单 */}
        <form onSubmit={handleSubmit} className="border-t p-4 space-y-2">
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Write a reply..."
            rows={3}
            maxLength={2000}
            className="border-input placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-ring/50 dark:bg-input/30 flex w-full rounded-md border bg-transparent px-3 py-2 text-sm shadow-xs outline-none focus-visible:ring-[3px] disabled:cursor-not-allowed disabled:opacity-50 resize-none"
          />
          <div className="flex justify-end">
            <LoadingButton
              type="submit"
              size="sm"
              loading={mutation.isPending}
              disabled={!content.trim()}
            >
              <Send className="size-3.5 mr-1.5" />
              Send Reply
            </LoadingButton>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  )
}
