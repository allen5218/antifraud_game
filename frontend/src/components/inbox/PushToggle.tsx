import { Bell, BellOff } from "lucide-react"
import { useEffect, useState } from "react"
import { inboxApi } from "@/hooks/useInbox"
import {
  type PushState,
  pushState,
  subscribePush,
  unsubscribePush,
} from "@/lib/push"

/** 收件匣上方的通知開關。後端沒設推播金鑰（push_available=false）就不顯示 */
export function PushToggle({ available }: { available: boolean }) {
  const [state, setState] = useState<PushState | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!available) return
    pushState()
      .then(setState)
      .catch(() => setState("unsupported"))
  }, [available])

  if (!available || state === null || state === "unsupported") return null

  if (state === "ios-needs-home") {
    return (
      <p className="rounded-xl bg-surface-2 px-3 py-2 text-sm text-muted-foreground">
        iPhone 要先用 Safari 的「分享」加入主畫面，從主畫面打開才收得到通知。
      </p>
    )
  }
  if (state === "denied") {
    return (
      <p className="rounded-xl bg-surface-2 px-3 py-2 text-sm text-muted-foreground">
        通知被關掉了，要到瀏覽器或手機的設定打開。
      </p>
    )
  }

  const toggle = async () => {
    setBusy(true)
    setFailed(false)
    try {
      if (state === "on") {
        const endpoint = await unsubscribePush()
        if (endpoint) await inboxApi.unsubscribe(endpoint)
        setState("off")
      } else {
        const { public_key } = await inboxApi.pushKey()
        const sub = public_key ? await subscribePush(public_key) : null
        if (sub) {
          await inboxApi.subscribe(sub.endpoint, sub.p256dh, sub.auth)
          setState("on")
        } else {
          setState(await pushState())
        }
      }
    } catch {
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  const on = state === "on"
  const Icon = on ? Bell : BellOff
  return (
    <div className="flex items-center gap-2 rounded-xl bg-surface-2 px-3 py-2">
      <Icon aria-hidden className="size-5 text-muted-foreground" />
      <span className="flex-1 text-sm">
        {failed
          ? "沒有設定成功，請再試一次"
          : on
            ? "有新訊息會通知你"
            : "沒開遊戲也收得到新訊息"}
      </span>
      <button
        type="button"
        onClick={toggle}
        disabled={busy}
        data-testid="push-toggle"
        className="rounded-lg bg-primary px-3 py-1.5 text-sm font-bold text-primary-foreground disabled:opacity-50"
      >
        {on ? "關閉通知" : "開啟通知"}
      </button>
    </div>
  )
}
