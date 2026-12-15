import type { ColumnDef } from "@tanstack/react-table"
import { Check, Copy } from "lucide-react"

import type { ItemPriority, ItemPublic, ItemStatus } from "@/client"
import type { DataTableFeatures } from "@/components/Common/DataTable"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { useCopyToClipboard } from "@/hooks/useCopyToClipboard"
import { cn } from "@/lib/utils"
import {
  ITEM_PRIORITY_CONFIG,
  ITEM_PRIORITY_OPTIONS,
  ITEM_STATUS_CONFIG,
  ITEM_STATUS_OPTIONS,
} from "./constants"
import { AgentAssistantSheet } from "./AgentAssistantSheet"
import { ItemActionsMenu } from "./ItemActionsMenu"
import { ItemCommentsSheet } from "./ItemCommentsSheet"

export {
  ITEM_PRIORITY_CONFIG,
  ITEM_PRIORITY_OPTIONS,
  ITEM_STATUS_CONFIG,
  ITEM_STATUS_OPTIONS,
}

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
    accessorKey: "priority",
    header: "Priority",
    cell: ({ row }) => {
      const priority: ItemPriority = row.original.priority ?? "medium"
      const config = ITEM_PRIORITY_CONFIG[priority]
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
      <div className="flex items-center justify-end gap-1">
        <ItemCommentsSheet item={row.original} />
        <AgentAssistantSheet item={row.original} />
        <ItemActionsMenu item={row.original} />
      </div>
    ),
  },
]
