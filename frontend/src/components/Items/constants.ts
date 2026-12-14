// ============================================================
// components/Items/constants.ts —— 工单状态与优先级的共享文案与配色
// ------------------------------------------------------------
// 集中管理 Status 和 Priority 的展示配置,供表格、筛选栏、
// 新建/编辑弹窗以及评论抽屉共同引用,避免多处写死或循环依赖。
// ============================================================

import type { ItemPriority, ItemStatus } from "@/client"

export const ITEM_STATUS_CONFIG: Record<
  ItemStatus,
  { label: string; className: string }
> = {
  open: {
    label: "Open",
    className: "border-blue-500/30 bg-blue-500/10 text-blue-500",
  },
  in_progress: {
    label: "In Progress",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-500",
  },
  resolved: {
    label: "Resolved",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-500",
  },
  closed: {
    label: "Closed",
    className: "border-muted-foreground/30 bg-muted text-muted-foreground",
  },
}

export const ITEM_STATUS_OPTIONS: { value: ItemStatus; label: string }[] = [
  { value: "open", label: ITEM_STATUS_CONFIG.open.label },
  { value: "in_progress", label: ITEM_STATUS_CONFIG.in_progress.label },
  { value: "resolved", label: ITEM_STATUS_CONFIG.resolved.label },
  { value: "closed", label: ITEM_STATUS_CONFIG.closed.label },
]

export const ITEM_PRIORITY_CONFIG: Record<
  ItemPriority,
  { label: string; className: string }
> = {
  low: {
    label: "Low",
    className: "border-slate-500/30 bg-slate-500/10 text-slate-400",
  },
  medium: {
    label: "Medium",
    className: "border-sky-500/30 bg-sky-500/10 text-sky-500",
  },
  high: {
    label: "High",
    className: "border-orange-500/30 bg-orange-500/10 text-orange-500",
  },
  urgent: {
    label: "Urgent",
    className: "border-red-500/30 bg-red-500/10 text-red-500",
  },
}

export const ITEM_PRIORITY_OPTIONS: { value: ItemPriority; label: string }[] = [
  { value: "low", label: ITEM_PRIORITY_CONFIG.low.label },
  { value: "medium", label: ITEM_PRIORITY_CONFIG.medium.label },
  { value: "high", label: ITEM_PRIORITY_CONFIG.high.label },
  { value: "urgent", label: ITEM_PRIORITY_CONFIG.urgent.label },
]
