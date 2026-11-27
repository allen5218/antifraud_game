import {
  ChevronLeft,
  Contact,
  Globe,
  Landmark,
  type LucideIcon,
  MessageSquareText,
  Newspaper,
  PhoneCall,
  PhoneIncoming,
  ShoppingBag,
  Wallet,
} from "lucide-react"
import { useState } from "react"
import type { InboxPhoneView } from "@/client"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { useInboxPhone } from "@/hooks/useInbox"
import { placeLabel } from "./labels"

const PLACE_ICONS: Record<string, LucideIcon> = {
  來電紀錄: PhoneIncoming,
  通訊錄: Contact,
  瀏覽器: Globe,
  銀行: Landmark,
  購物: ShoppingBag,
  錢包: Wallet,
  新聞: Newspaper,
  "165": PhoneCall,
  對話: MessageSquareText,
}

/**
 * 「我的手機」：自己查證。每次都是同樣幾個地方，線索藏在哪裡看不出來；
 * 最後一格是用對方給的電話或連結去問（接起來的一定說沒問題）。
 */
export function PhoneSheet({
  eventId,
  places,
  askThemLabel,
  open,
  onOpenChange,
}: {
  eventId: string
  places: string[]
  askThemLabel: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const lookup = useInboxPhone(eventId)
  const [view, setView] = useState<InboxPhoneView | null>(null)

  const openPlace = (place: string) => {
    lookup.mutate(place, { onSuccess: setView })
  }
  const close = (next: boolean) => {
    if (!next) setView(null)
    onOpenChange(next)
  }

  return (
    <Sheet open={open} onOpenChange={close}>
      <SheetContent side="bottom" className="mx-auto max-w-md rounded-t-3xl">
        <SheetHeader>
          <SheetTitle>我的手機</SheetTitle>
          <SheetDescription>自己查查看，再決定要不要照做。</SheetDescription>
        </SheetHeader>
        {view ? (
          <div className="space-y-3 px-4 pb-6" data-testid="phone-view">
            <button
              type="button"
              onClick={() => setView(null)}
              className="flex items-center gap-1 text-sm font-semibold text-primary"
            >
              <ChevronLeft aria-hidden className="size-4" />
              回手機
            </button>
            <h3 className="text-lg font-bold">
              {view.place === "ask_them" ? view.title : placeLabel(view.place)}
            </h3>
            <p className="rounded-2xl bg-surface-2 p-4 text-base leading-relaxed">
              {view.text}
            </p>
          </div>
        ) : (
          <div className="px-4 pb-6">
            <div className="grid grid-cols-3 gap-3">
              {places.map((place) => {
                const Icon = PLACE_ICONS[place] ?? Globe
                return (
                  <button
                    key={place}
                    type="button"
                    onClick={() => openPlace(place)}
                    disabled={lookup.isPending}
                    data-testid={`phone-place-${place}`}
                    className="flex flex-col items-center gap-1.5 rounded-2xl bg-surface-2 px-2 py-3 text-sm disabled:opacity-60"
                  >
                    <Icon aria-hidden className="size-6 text-primary" />
                    {placeLabel(place)}
                  </button>
                )
              })}
            </div>
            <button
              type="button"
              onClick={() => openPlace("ask_them")}
              disabled={lookup.isPending}
              data-testid="phone-ask-them"
              className="mt-3 w-full rounded-2xl border border-border px-3 py-3 text-sm font-semibold disabled:opacity-60"
            >
              {askThemLabel}
            </button>
            {lookup.isError && (
              <p
                role="alert"
                className="mt-2 text-center text-sm text-destructive"
              >
                打不開，請再試一次
              </p>
            )}
          </div>
        )}
      </SheetContent>
    </Sheet>
  )
}
