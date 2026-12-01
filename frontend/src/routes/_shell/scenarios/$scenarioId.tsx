import { createFileRoute, redirect } from "@tanstack/react-router"

export const Route = createFileRoute("/_shell/scenarios/$scenarioId")({
  beforeLoad: () => {
    throw redirect({ to: "/messages", replace: true })
  },
})
