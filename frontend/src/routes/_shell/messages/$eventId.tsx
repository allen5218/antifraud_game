import { createFileRoute, Link } from "@tanstack/react-router"
import { ChatView } from "@/components/inbox/ChatView"
import { useInboxEvent } from "@/hooks/useInbox"

export const Route = createFileRoute("/_shell/messages/$eventId")({
  component: ChatRoute,
})

function ChatRoute() {
  const { eventId } = Route.useParams()
  const { data, isPending, isError } = useInboxEvent(eventId)
  if (isPending) {
    return <p className="py-12 text-center text-muted-foreground">載入中…</p>
  }
  if (isError) {
    return (
      <div className="py-12 text-center">
        <p className="text-muted-foreground">找不到這段對話</p>
        <Link
          to="/messages"
          className="mt-3 inline-block font-bold text-primary"
        >
          回訊息列表
        </Link>
      </div>
    )
  }
  return <ChatView key={eventId} detail={data} />
}
