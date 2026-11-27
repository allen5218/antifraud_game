import {
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { type InboxDetail, InboxService } from "@/client"
import { HOME_SUMMARY_KEY } from "@/hooks/useHomeSummary"
import { refreshPracticeProfileSoon } from "@/hooks/usePractice"

/** API 都經過這一層，測試 spy 這裡 */
export const inboxApi = {
  list: () => InboxService.listEvents(),
  unread: () => InboxService.unread(),
  read: (eventId: string) => InboxService.readEvent({ eventId }),
  send: (eventId: string, text: string) =>
    InboxService.sendMessage({ eventId, requestBody: { text } }),
  act: (eventId: string, offerId: string) =>
    InboxService.act({ eventId, requestBody: { offer_id: offerId } }),
  report: (eventId: string) => InboxService.report({ eventId }),
  block: (eventId: string) => InboxService.block({ eventId }),
  phone: (eventId: string, place: string) =>
    InboxService.phone({ eventId, place }),
  pushKey: () => InboxService.pushKey(),
  subscribe: (endpoint: string, p256dh: string, auth: string) =>
    InboxService.pushSubscribe({
      requestBody: { endpoint, keys: { p256dh, auth } },
    }),
  unsubscribe: (endpoint: string) =>
    InboxService.pushUnsubscribe({ requestBody: { endpoint } }),
}

export const INBOX_KEY = ["inbox"] as const

// 收件匣會排程與送達訊息（寫入），不能放進路由 loader
export const inboxListQuery = queryOptions({
  queryKey: [...INBOX_KEY, "list"],
  queryFn: () => inboxApi.list(),
  refetchInterval: 60_000,
})

export function useInboxList() {
  return useQuery(inboxListQuery)
}

/** 分頁上的紅點：遊戲開著時每分鐘問一次，送達時間到的訊息就會出現 */
export function useInboxUnread(enabled = true) {
  return useQuery({
    queryKey: [...INBOX_KEY, "unread"],
    queryFn: () => inboxApi.unread(),
    refetchInterval: 60_000,
    enabled,
  })
}

export function useInboxEvent(eventId: string) {
  return useQuery({
    queryKey: [...INBOX_KEY, "event", eventId],
    queryFn: () => inboxApi.read(eventId),
  })
}

function useEventMutation<T>(
  eventId: string,
  fn: (arg: T) => Promise<InboxDetail>,
  { settled = false }: { settled?: boolean } = {},
) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: (detail) => {
      qc.setQueryData([...INBOX_KEY, "event", eventId], detail)
      qc.invalidateQueries({ queryKey: [...INBOX_KEY, "list"] })
      qc.invalidateQueries({ queryKey: [...INBOX_KEY, "unread"] })
      // 付錢、交房、結算都會改到現金與房產
      qc.invalidateQueries({ queryKey: ["economy"] })
      qc.invalidateQueries({ queryKey: HOME_SUMMARY_KEY })
      if (settled || detail.result) refreshPracticeProfileSoon(qc)
    },
  })
}

export function useSendInboxMessage(eventId: string) {
  return useEventMutation(eventId, (text: string) =>
    inboxApi.send(eventId, text),
  )
}

export function useInboxAct(eventId: string) {
  return useEventMutation(eventId, (offerId: string) =>
    inboxApi.act(eventId, offerId),
  )
}

export function useInboxClose(eventId: string) {
  return useEventMutation(
    eventId,
    (how: "report" | "block") =>
      how === "report" ? inboxApi.report(eventId) : inboxApi.block(eventId),
    { settled: true },
  )
}

export function useInboxPhone(eventId: string) {
  return useMutation({
    mutationFn: (place: string) => inboxApi.phone(eventId, place),
  })
}
