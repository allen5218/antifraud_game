import { createFileRoute, redirect } from "@tanstack/react-router"

// 舊版情境對抗已經換成分頁「訊息」；舊連結（房間、選單、作業）都轉過去
export const Route = createFileRoute("/_shell/scenarios/")({
  beforeLoad: () => {
    throw redirect({ to: "/messages", replace: true })
  },
})
