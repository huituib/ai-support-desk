import type { ColumnDef } from "@tanstack/react-table"
import { Check, Copy } from "lucide-react"

import type { ItemPublic, ItemStatus } from "@/client"
import type { DataTableFeatures } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { useCopyToClipboard } from "@/hooks/useCopyToClipboard"
import { cn } from "@/lib/utils"
import { ItemActionsMenu } from "./ItemActionsMenu"

// 工单状态的展示文案与配色配置(供表格标签、筛选下拉框、编辑弹窗共用,避免多处写死)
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

function CopyId({ id }: { id: string }) {
  const [copiedText, copy] = useCopyToClipboard()
  const isCopied = copiedText === id

  return (
    <div className="flex items-center gap-1.5 group">
      <span className="font-mono text-xs text-muted-foreground">{id}</span>
      <Button
        variant="ghost"
        size="icon"
        className="size-6 opacity-0 group-hover:opacity-100 transition-opacity"
        onClick={() => copy(id)}
      >
        {isCopied ? (
          <Check className="size-3 text-green-500" />
        ) : (
          <Copy className="size-3" />
        )}
        <span className="sr-only">Copy ID</span>
      </Button>
    </div>
  )
}

export const columns: ColumnDef<DataTableFeatures, ItemPublic>[] = [
  {
    accessorKey: "id",
    header: "ID",
    cell: ({ row }) => <CopyId id={row.original.id} />,
  },
  {
    accessorKey: "title",
    header: "Title",
    cell: ({ row }) => (
      <span className="font-medium">{row.original.title}</span>
    ),
  },
  {
    accessorKey: "status",
    header: "Status",
    cell: ({ row }) => {
      const status: ItemStatus = row.original.status ?? "open"
      const config = ITEM_STATUS_CONFIG[status]
      return (
        <Badge variant="outline" className={config.className}>
          {config.label}
        </Badge>
      )
    },
  },
  {
    accessorKey: "description",
    header: "Description",
    cell: ({ row }) => {
      const description = row.original.description
      return (
        <span
          className={cn(
            "max-w-xs truncate block text-muted-foreground",
            !description && "italic",
          )}
        >
          {description || "No description"}
        </span>
      )
    },
  },
  {
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex justify-end">
        <ItemActionsMenu item={row.original} />
      </div>
    ),
  },
]
