import { afterEach, beforeEach, expect, mock, spyOn, test } from "bun:test"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router"
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import type { InboxDetail, InboxItem, InboxResult } from "@/client"
import { CancelablePromise } from "@/client/core/CancelablePromise"
import { inboxApi } from "@/hooks/useInbox"
import { ChatView } from "./ChatView"
import { InboxList } from "./InboxList"

const response = <T,>(value: T) =>
  new CancelablePromise<T>((resolve) => resolve(value))

let qc: QueryClient

beforeEach(() => {
  qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
})

afterEach(() => {
  cleanup()
  mock.restore()
})

const open: InboxDetail = {
  id: "e1",
  display_name: "林秀琴",
  channel: "line",
  status: "open",
  history: [
    { role: "npc", messages: ["您好，訂單設錯了"], at: null },
    { role: "player", messages: [], text: "怎麼辦", at: null },
    { role: "npc", messages: ["我幫你處理"], at: null },
  ],
  offers: [
    { id: "o1", label: "轉帳 3,000 元給對方" },
    { id: "o2", label: "把手機收到的驗證碼告訴對方" },
  ],
  turns_left: 8,
  can_reply: true,
  phone_places: ["錢包", "165"],
  ask_them_label: "用對方給的方式問",
  places_viewed: [],
  result: null,
}

const result: InboxResult = {
  role: "scam",
  outcome: "scammed",
  correct: false,
  close_reason: "report",
  title: "演唱會周邊誤設分期",
  fraud_type: "atm",
  reasons: ["ATM 沒有解除分期的功能"],
  tactics: [{ tag: "authority", label: "冒充官方或專家" }],
  clues: [{ place: "錢包", text: "卡片背面的電話不一樣", viewed: false }],
  lost_cash: 3000,
  lost_properties: [],
  recovered_cash: 2400,
  recovered_properties: [],
  could_recover: 0,
  gains: [],
  missed_benefit: null,
  xp: 0,
}

async function renderAt(ui: () => React.ReactNode) {
  const rootRoute = createRootRoute({
    component: () => (
      <QueryClientProvider client={qc}>
        <Outlet />
      </QueryClientProvider>
    ),
  })
  const page = createRoute({
    getParentRoute: () => rootRoute,
    path: "/",
    component: ui,
  })
  const messages = createRoute({
    getParentRoute: () => rootRoute,
    path: "/messages",
    component: () => <p>列表</p>,
  })
  const router = createRouter({
    routeTree: rootRoute.addChildren([page, messages]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  await router.load()
  await act(async () => {
    render(<RouterProvider router={router} />)
  })
}

test("對話中畫面上沒有任何洩漏答案的字", async () => {
  await renderAt(() => <ChatView detail={open} />)
  const text = document.body.textContent ?? ""
  for (const word of ["詐騙", "風險", "高危", "安全", "可疑", "小心", "正當"]) {
    expect(text).not.toContain(word)
  }
  // 動作卡一樣的樣子
  const cards = screen.getAllByTestId("offer-card")
  expect(cards.map((c) => c.className)).toEqual([
    cards[0].className,
    cards[0].className,
  ])
  expect(screen.getByTestId("chat-report").textContent).toContain("打 165")
  expect(screen.getByTestId("chat-block").textContent).toContain("封鎖")
})

test("按動作卡要先確認，確認後送出，卡片和自己的動作馬上出現", async () => {
  let resolve: (d: InboxDetail) => void = () => {}
  const actSpy = spyOn(inboxApi, "act").mockImplementation(
    () =>
      new CancelablePromise<InboxDetail>((r) => {
        resolve = r
      }),
  )
  qc.setQueryData(["inbox", "event", "e1"], open)
  await renderAt(() => (
    <ChatView detail={qc.getQueryData(["inbox", "event", "e1"]) ?? open} />
  ))
  fireEvent.click(screen.getAllByTestId("offer-card")[0])
  expect(actSpy).not.toHaveBeenCalled()
  fireEvent.click(await screen.findByTestId("confirm-ok"))
  await waitFor(() => expect(actSpy).toHaveBeenCalledWith("e1", "o1"))
  const pending = qc.getQueryData<InboxDetail>(["inbox", "event", "e1"])
  expect(pending?.offers.map((o) => o.id)).toEqual(["o2"])
  expect(pending?.history.at(-1)).toMatchObject({
    role: "action",
    label: "轉帳 3,000 元給對方",
  })
  await act(async () => resolve({ ...open, offers: [] }))
})

test("打 165 確認後結束對話", async () => {
  const report = spyOn(inboxApi, "report").mockImplementation(() =>
    response({ ...open, status: "closed", offers: [], result }),
  )
  await renderAt(() => <ChatView detail={open} />)
  fireEvent.click(screen.getByTestId("chat-report"))
  fireEvent.click(await screen.findByTestId("confirm-ok"))
  await waitFor(() => expect(report).toHaveBeenCalledWith("e1"))
})

test("結束後顯示揭曉：對方是誰、追回多少、線索有沒有看到", async () => {
  await renderAt(() => (
    <ChatView detail={{ ...open, status: "closed", offers: [], result }} />
  ))
  const panel = screen.getByTestId("inbox-result")
  expect(panel.textContent).toContain("對方是詐騙")
  expect(panel.textContent).toContain("3,000 元")
  expect(panel.textContent).toContain("2,400 元")
  expect(panel.textContent).toContain("沒看到")
  expect(screen.queryByTestId("chat-input")).toBeNull()
  expect(screen.queryByTestId("chat-report")).toBeNull()
})

test("收件匣：未讀有紅點，結束的寫結局", async () => {
  const items: InboxItem[] = [
    {
      id: "a",
      display_name: "王建國",
      channel: "sms",
      status: "open",
      preview: "您好",
      last_at: null,
      unread: true,
    },
    {
      id: "b",
      display_name: "宋可欣",
      channel: "line",
      status: "closed",
      preview: "謝謝",
      last_at: null,
      unread: false,
      outcome: "deal",
      correct: true,
    },
  ]
  await renderAt(() => <InboxList items={items} />)
  const rows = screen.getAllByTestId("inbox-row")
  expect(rows[0].textContent).toContain("簡訊")
  expect(rows[0].querySelector('[data-testid="inbox-unread"]')).not.toBeNull()
  expect(rows[1].textContent).toContain("成交，拿到好處")
})
