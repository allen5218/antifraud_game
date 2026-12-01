import { Link } from "@tanstack/react-router"
import {
  Ban,
  ChevronLeft,
  CircleCheck,
  PhoneCall,
  SendHorizontal,
  Smartphone,
} from "lucide-react"
import { type ReactNode, useEffect, useRef, useState } from "react"
import type { InboxDetail, InboxEntry } from "@/client"
import { ExamInProgress } from "@/components/exam/ExamInProgress"
import { errorCode } from "@/components/exam/exam"
import { chatDay, chatTime } from "@/components/scenario/MessageList"
import {
  MESSAGE_MAX_CHARS,
  messageRejection,
} from "@/components/scenario/messageRejection"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  useInboxAct,
  useInboxClose,
  useSendInboxMessage,
} from "@/hooks/useInbox"
import { cn } from "@/lib/utils"
import { ContactAvatar } from "./ContactAvatar"
import { channelLabel } from "./labels"
import { PhoneSheet } from "./PhoneSheet"
import { ResultPanel } from "./ResultPanel"

type Pending =
  | { kind: "offer"; id: string; label: string }
  | { kind: "report" }
  | { kind: "block" }

const CONFIRM: Record<
  Pending["kind"],
  (p: Pending) => { title: string; body: string; ok: string }
> = {
  offer: (p) => ({
    title: "確定要這樣做嗎？",
    body: p.kind === "offer" ? p.label : "",
    ok: "確定",
  }),
  report: () => ({
    title: "打 165 報案",
    body: "報案後這段對話就結束了。",
    ok: "打 165",
  }),
  block: () => ({
    title: "封鎖對方",
    body: "封鎖後這段對話就結束了。",
    ok: "封鎖",
  }),
}

function Time({ at }: { at?: string | null }) {
  const time = chatTime(at ?? null)
  return time ? (
    <time className="shrink-0 text-[10px] text-muted-foreground">{time}</time>
  ) : null
}

function Bubbles({
  history,
  name,
  typing,
}: {
  history: InboxEntry[]
  name: string
  typing: boolean
}) {
  const end = useRef<HTMLDivElement>(null)
  // 自己的訊息先畫上去、對方回覆再換掉「輸入中」時，則數可能一樣，所以兩個都看
  const count = history.length
  useEffect(() => {
    if (count > 0 || typing) end.current?.scrollIntoView({ block: "end" })
  }, [count, typing])
  const nodes: ReactNode[] = []
  let shownDay = ""
  history.forEach((entry, i) => {
    const day = entry.at ? chatDay(entry.at) : ""
    if (day && day !== shownDay) {
      shownDay = day
      nodes.push(
        <div
          key={`day-${i}`}
          className="self-center rounded-full bg-foreground/10 px-3 py-0.5 text-[11px] text-muted-foreground"
        >
          {day}
        </div>,
      )
    }
    if (entry.role === "npc") {
      nodes.push(
        <div key={i} className="flex items-start gap-2">
          <ContactAvatar name={name} className="size-9 text-sm" />
          <div className="flex min-w-0 flex-1 flex-col items-start gap-1">
            {entry.messages?.map((m, j) => (
              <div
                key={`${i}-${j}`}
                className="flex max-w-[85%] items-end gap-1.5"
              >
                <p className="whitespace-pre-wrap break-words rounded-2xl rounded-tl-sm bg-card px-3 py-2 text-base shadow-sm">
                  {m}
                </p>
                {j === (entry.messages?.length ?? 0) - 1 && (
                  <Time at={entry.at} />
                )}
              </div>
            ))}
          </div>
        </div>,
      )
    } else if (entry.role === "player") {
      nodes.push(
        <div key={i} className="flex items-end justify-end gap-1.5">
          <Time at={entry.at} />
          <p className="max-w-[80%] whitespace-pre-wrap break-words rounded-2xl rounded-tr-sm bg-primary px-3 py-2 text-base text-primary-foreground">
            {entry.text}
          </p>
        </div>,
      )
    } else {
      nodes.push(
        <div
          key={i}
          data-testid="chat-action"
          className="flex items-end justify-end gap-1.5"
        >
          <Time at={entry.at} />
          <p className="flex max-w-[80%] items-center gap-2 rounded-2xl border border-primary/40 bg-primary/10 px-3 py-2 text-sm font-semibold">
            <CircleCheck aria-hidden className="size-4 shrink-0 text-primary" />
            {entry.label}
          </p>
        </div>,
      )
    }
  })
  return (
    <div className="flex flex-col gap-3 p-3" data-testid="chat-messages">
      {nodes}
      {typing && (
        <div className="flex items-center gap-2" data-testid="chat-typing">
          <ContactAvatar name={name} className="size-9 text-sm" />
          <span className="rounded-2xl bg-card px-3 py-2 text-muted-foreground shadow-sm">
            ・・・
          </span>
        </div>
      )}
      <div ref={end} />
    </div>
  )
}

/** 訊息分頁的聊天畫面：像聊天軟體，下面一排動作卡，右上「打 165」「封鎖」。 */
export function ChatView({ detail }: { detail: InboxDetail }) {
  const send = useSendInboxMessage(detail.id)
  const act = useInboxAct(detail.id)
  const close = useInboxClose(detail.id)
  const [text, setText] = useState("")
  const [pending, setPending] = useState<Pending | null>(null)
  const [phoneOpen, setPhoneOpen] = useState(false)
  const open = detail.status === "open"
  const busy = send.isPending || act.isPending || close.isPending

  const examLocked = [send.error, act.error, close.error].find(
    (e) => errorCode(e) === "exam_in_progress",
  )
  if (examLocked) return <ExamInProgress error={examLocked} />

  const submit = () => {
    const trimmed = text.trim()
    if (!trimmed || busy || !detail.can_reply) return
    setText("")
    send.mutate(trimmed, { onError: () => setText(trimmed) })
  }
  const confirm = () => {
    if (!pending) return
    if (pending.kind === "offer")
      act.mutate({ id: pending.id, label: pending.label })
    else close.mutate(pending.kind)
    setPending(null)
  }
  const error = send.error ?? act.error ?? close.error
  const errorText = error
    ? (messageRejection(errorCode(error)) ??
      (errorCode(error) === "agent_failed"
        ? "對方沒有回應，請再傳一次"
        : "沒有送出，請再試一次"))
    : null
  const dialog = pending ? CONFIRM[pending.kind](pending) : null

  return (
    <div className="flex h-full flex-col bg-surface-2">
      <header className="flex items-center gap-2 border-b bg-background px-2 py-2">
        <Link
          to="/messages"
          aria-label="回訊息列表"
          className="rounded-full p-1.5 text-muted-foreground hover:bg-muted"
        >
          <ChevronLeft aria-hidden className="size-6" />
        </Link>
        <ContactAvatar name={detail.display_name} className="size-9 text-sm" />
        <span className="min-w-0 flex-1">
          <span className="block truncate font-bold">
            {detail.display_name}
          </span>
          <span className="text-xs text-muted-foreground">
            {channelLabel(detail.channel)}
          </span>
        </span>
        {open ? (
          <>
            <button
              type="button"
              onClick={() => setPending({ kind: "report" })}
              disabled={busy}
              data-testid="chat-report"
              className="flex items-center gap-1 rounded-full border border-border px-3 py-1.5 text-sm font-bold disabled:opacity-50"
            >
              <PhoneCall aria-hidden className="size-4" />打 165
            </button>
            <button
              type="button"
              onClick={() => setPending({ kind: "block" })}
              disabled={busy}
              data-testid="chat-block"
              className="flex items-center gap-1 rounded-full border border-border px-3 py-1.5 text-sm font-bold disabled:opacity-50"
            >
              <Ban aria-hidden className="size-4" />
              封鎖
            </button>
          </>
        ) : (
          <span className="text-sm text-muted-foreground">已結束</span>
        )}
      </header>

      <div className="flex-1 overflow-y-auto">
        <Bubbles
          history={detail.history}
          name={detail.display_name}
          typing={send.isPending || act.isPending}
        />
        {detail.result && <ResultPanel result={detail.result} />}
      </div>

      {open && (
        <div className="border-t bg-background">
          {detail.offers.length > 0 && (
            <div
              className="flex gap-2 overflow-x-auto px-3 pt-3"
              data-testid="offer-row"
            >
              {detail.offers.map((offer) => (
                <button
                  key={offer.id}
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    setPending({
                      kind: "offer",
                      id: offer.id,
                      label: offer.label,
                    })
                  }
                  data-testid="offer-card"
                  className="min-w-40 max-w-56 shrink-0 rounded-2xl border border-border bg-card px-3 py-3 text-left text-sm font-semibold shadow-sm disabled:opacity-50"
                >
                  {offer.label}
                </button>
              ))}
            </div>
          )}
          {errorText && (
            <p
              role="alert"
              className="px-3 pt-2 text-center text-sm text-destructive"
            >
              {errorText}
            </p>
          )}
          {detail.turns_left <= 3 && (
            <p className="px-3 pt-2 text-center text-xs text-muted-foreground">
              {detail.can_reply
                ? `還能回 ${detail.turns_left} 則`
                : "對話次數用完了，可以封鎖、打 165，或先放著"}
            </p>
          )}
          <form
            className="flex items-center gap-2 p-3"
            onSubmit={(e) => {
              e.preventDefault()
              submit()
            }}
          >
            <button
              type="button"
              onClick={() => setPhoneOpen(true)}
              aria-label="我的手機"
              data-testid="phone-open"
              className="flex flex-col items-center rounded-xl px-1.5 text-[11px] text-muted-foreground"
            >
              <Smartphone aria-hidden className="size-6" />
              我的手機
            </button>
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={MESSAGE_MAX_CHARS}
              disabled={!detail.can_reply || busy}
              placeholder={detail.can_reply ? "輸入訊息" : ""}
              data-testid="chat-input"
              className="min-w-0 flex-1 rounded-full border border-border bg-background px-4 py-2.5 text-base disabled:opacity-50"
            />
            <button
              type="submit"
              aria-label="送出"
              disabled={!text.trim() || !detail.can_reply || busy}
              data-testid="chat-send"
              className="rounded-full bg-primary p-2.5 text-primary-foreground disabled:opacity-40"
            >
              <SendHorizontal aria-hidden className="size-5" />
            </button>
          </form>
        </div>
      )}

      <PhoneSheet
        eventId={detail.id}
        places={detail.phone_places}
        askThemLabel={detail.ask_them_label}
        open={phoneOpen}
        onOpenChange={setPhoneOpen}
      />

      <Dialog
        open={pending !== null}
        onOpenChange={(o) => !o && setPending(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{dialog?.title}</DialogTitle>
            <DialogDescription className="text-base text-foreground">
              {dialog?.body}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="flex-row gap-2">
            <button
              type="button"
              onClick={() => setPending(null)}
              className="flex-1 rounded-xl border border-border py-2.5 font-bold"
            >
              取消
            </button>
            <button
              type="button"
              onClick={confirm}
              data-testid="confirm-ok"
              className={cn(
                "flex-1 rounded-xl bg-primary py-2.5 font-bold text-primary-foreground",
              )}
            >
              {dialog?.ok}
            </button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
