import { Link } from "@tanstack/react-router"
import { Check, Eye, EyeOff } from "lucide-react"
import { useEffect, useRef } from "react"
import type { InboxResult } from "@/client"
import { cn } from "@/lib/utils"
import { formatMoney, parseBigIntSafe } from "@/utils/money"
import { outcomeLabel, placeLabel } from "./labels"

function MoneyLine({ label, value }: { label: string; value: string }) {
  return (
    <li className="flex justify-between gap-3">
      <span className="text-muted-foreground">{label}</span>
      <span className="font-bold">{value}</span>
    </li>
  )
}

/** 對話結束後的揭曉：對方是誰、財產怎麼了、破綻或可信的地方、線索看了哪些 */
export function ResultPanel({ result }: { result: InboxResult }) {
  const scam = result.role === "scam"
  const lost = parseBigIntSafe(result.lost_cash)
  const recovered = parseBigIntSafe(result.recovered_cash)
  const couldRecover = parseBigIntSafe(result.could_recover)
  // 揭曉出現時捲過來，不用自己往下找
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    ref.current?.scrollIntoView?.({ behavior: "smooth", block: "start" })
  }, [])
  return (
    <section
      ref={ref}
      data-testid="inbox-result"
      className="space-y-4 rounded-t-3xl border-t bg-background p-4"
    >
      <header className="space-y-1">
        <p
          className={cn("text-xl font-bold", scam ? "text-scam" : "text-legit")}
        >
          {scam ? "對方是詐騙" : "對方是真的"}
        </p>
        <p className="text-base">
          {outcomeLabel(result.outcome)}
          {result.xp > 0 && (
            <span className="ml-2 text-sm font-bold text-primary">
              經驗值 +{result.xp}
            </span>
          )}
        </p>
        <p className="text-sm text-muted-foreground">{result.title}</p>
      </header>

      {(lost > 0n ||
        result.lost_properties.length > 0 ||
        result.gains.length > 0 ||
        result.missed_benefit) && (
        <ul className="space-y-1 rounded-2xl bg-surface-2 p-3 text-sm">
          {lost > 0n && (
            <MoneyLine label="被拿走" value={`${formatMoney(lost)} 元`} />
          )}
          {result.lost_properties.map((name) => (
            <MoneyLine key={`lost-${name}`} label="被過戶" value={name} />
          ))}
          {recovered > 0n && (
            <MoneyLine
              label="打 165 追回"
              value={`${formatMoney(recovered)} 元`}
            />
          )}
          {result.recovered_properties.map((name) => (
            <MoneyLine key={`back-${name}`} label="及時擋下過戶" value={name} />
          ))}
          {couldRecover > 0n && (
            <li className="pt-1 text-muted-foreground">
              發現被騙馬上打 165，大約能追回 {formatMoney(couldRecover)} 元。
            </li>
          )}
          {result.gains.map((gain) => (
            <li key={gain.note} className="text-foreground">
              {gain.note}
            </li>
          ))}
          {result.missed_benefit && (
            <li className="text-muted-foreground">
              錯過的好處：{result.missed_benefit}
            </li>
          )}
        </ul>
      )}

      {result.reasons.length > 0 && (
        <div className="space-y-1.5">
          <h3 className="text-sm font-bold">
            {scam ? "可以看出是詐騙的地方" : "可以確認是真的地方"}
          </h3>
          <ul className="space-y-1.5 text-sm leading-relaxed">
            {result.reasons.map((reason) => (
              <li key={reason} className="flex gap-2">
                <Check
                  aria-hidden
                  className="mt-0.5 size-4 shrink-0 text-primary"
                />
                {reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {scam && result.tactics.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {result.tactics.map((t) => (
            <span
              key={t.tag}
              className="rounded-full bg-surface-3 px-3 py-1 text-xs font-semibold"
            >
              {t.label}
            </span>
          ))}
        </div>
      )}

      {result.clues.length > 0 && (
        <div className="space-y-1.5">
          <h3 className="text-sm font-bold">手機裡藏的線索</h3>
          <ul className="space-y-1.5 text-sm">
            {result.clues.map((clue) => {
              const Icon = clue.viewed ? Eye : EyeOff
              return (
                <li key={clue.place} className="flex gap-2">
                  <Icon
                    aria-hidden
                    className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                  />
                  <span>
                    <span className="font-semibold">
                      {placeLabel(clue.place)}
                    </span>
                    <span className="ml-1 text-xs text-muted-foreground">
                      {clue.viewed ? "你看過" : "沒看到"}
                    </span>
                    <span className="block text-muted-foreground">
                      {clue.text}
                    </span>
                  </span>
                </li>
              )
            })}
          </ul>
        </div>
      )}

      <Link
        to="/messages"
        className="block rounded-xl bg-primary py-3 text-center font-bold text-primary-foreground"
      >
        回訊息列表
      </Link>
    </section>
  )
}
