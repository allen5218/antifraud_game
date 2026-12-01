import { cn } from "@/lib/utils"
import { initialOf } from "./labels"

/** 聯絡人的圓形頭貼，所有人長一樣（只有名字的第一個字），不洩漏對方是誰 */
export function ContactAvatar({
  name,
  className,
}: {
  name: string
  className?: string
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "flex size-10 shrink-0 items-center justify-center rounded-full bg-surface-3 font-bold text-foreground",
        className,
      )}
    >
      {initialOf(name)}
    </span>
  )
}
