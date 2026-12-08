import { createFileRoute } from "@tanstack/react-router"
import { InboxList } from "@/components/inbox/InboxList"
import { PushToggle } from "@/components/inbox/PushToggle"
import { useInboxList } from "@/hooks/useInbox"

export const Route = createFileRoute("/_shell/messages/")({
  component: MessagesPage,
})

/** 分頁「訊息」：隨時會有人找上門，有詐騙也有真的。 */
function MessagesPage() {
  const { data, isPending, isError, refetch } = useInboxList()
  return (
    <div className="mx-auto max-w-md space-y-3">
      <PushToggle available={data?.push_available ?? false} />
      {isPending ? (
        <div className="h-48 animate-pulse rounded-2xl bg-surface-2" />
      ) : isError ? (
        <div className="py-12 text-center">
          <p className="text-muted-foreground">訊息沒有載入</p>
          <button
            type="button"
            onClick={() => refetch()}
            className="mt-3 rounded-xl bg-primary px-4 py-2 font-bold text-primary-foreground"
          >
            再試一次
          </button>
        </div>
      ) : (
        <InboxList items={data.items} />
      )}
    </div>
  )
}
