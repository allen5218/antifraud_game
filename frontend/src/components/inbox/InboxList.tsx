import { Link } from "@tanstack/react-router"
import type { InboxItem } from "@/client"
import { chatTime } from "@/components/scenario/MessageList"
import { cn } from "@/lib/utils"
import { ContactAvatar } from "./ContactAvatar"
import { channelLabel, outcomeLabel } from "./labels"

/** 像聊天軟體的聊天列表：頭貼、名字、最後一句、時間、未讀紅點 */
export function InboxList({ items }: { items: InboxItem[] }) {
  if (items.length === 0) {
    return (
      <p
        data-testid="inbox-empty"
        className="py-16 text-center text-muted-foreground"
      >
        目前沒有訊息
      </p>
    )
  }
  return (
    <ul className="divide-y divide-border" data-testid="inbox-list">
      {items.map((item) => {
        const closed = item.status === "closed"
        return (
          <li key={item.id}>
            <Link
              to="/messages/$eventId"
              params={{ eventId: item.id }}
              data-testid="inbox-row"
              className="flex items-center gap-3 px-1 py-3 hover:bg-surface-2"
            >
              <ContactAvatar name={item.display_name} className="size-12" />
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline gap-2">
                  <span
                    className={cn(
                      "truncate text-base",
                      item.unread ? "font-bold" : "font-semibold",
                    )}
                  >
                    {item.display_name}
                  </span>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {channelLabel(item.channel)}
                  </span>
                </span>
                <span
                  className={cn(
                    "block truncate text-sm",
                    item.unread ? "text-foreground" : "text-muted-foreground",
                  )}
                >
                  {closed
                    ? `已結束・${outcomeLabel(item.outcome)}`
                    : item.preview}
                </span>
              </span>
              <span className="flex shrink-0 flex-col items-end gap-1">
                <span className="text-xs text-muted-foreground">
                  {chatTime(item.last_at)}
                </span>
                {item.unread && (
                  <span
                    data-testid="inbox-unread"
                    className="size-2.5 rounded-full bg-primary"
                  />
                )}
              </span>
            </Link>
          </li>
        )
      })}
    </ul>
  )
}
