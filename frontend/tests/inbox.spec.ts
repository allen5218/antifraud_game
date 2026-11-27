import { expect, test } from "@playwright/test"
import { createUser } from "./utils/privateApi"
import { randomEmail, randomPassword } from "./utils/random"
import { logInUser } from "./utils/user"

test.use({ storageState: { cookies: [], origins: [] } })

// 不需要 AI 金鑰：用本機的立即觸發端點來一則，查手機、打 165、看揭曉
test("訊息分頁：來一則訊息，查我的手機，打 165 後揭曉", async ({
  page,
  request,
}) => {
  const email = randomEmail()
  const password = randomPassword()
  await createUser({ email, password })
  await logInUser(page, email, password)
  const token = await page.evaluate(() => localStorage.getItem("access_token"))
  const created = await request.post(
    `${process.env.VITE_API_URL}/api/v1/inbox/trigger`,
    {
      headers: { Authorization: `Bearer ${token}` },
      data: { script_key: "scam-atm-001" },
    },
  )
  test.skip(!created.ok(), "這個環境不能用立即觸發（不是本機環境）")
  const { id } = await created.json()

  // 桌機是左側的分頁（手機是底部分頁），兩邊同一份 tabs.ts
  await page.getByTestId("rail-tab-messages").click()
  await expect(page).toHaveURL(/\/messages$/)
  const row = page.getByTestId("inbox-row").filter({ hasText: "演唱會" })
  await expect(row).toBeVisible()
  await row.click()
  await expect(page).toHaveURL(new RegExp(`/messages/${id}`))
  await expect(page.getByTestId("chat-messages")).toContainText("十二期分期")

  await page.getByTestId("phone-open").click()
  await page.getByTestId("phone-ask-them").click()
  await expect(page.getByTestId("phone-view")).toContainText("照指示")
  await page.keyboard.press("Escape")

  await page.getByTestId("chat-report").click()
  await page.getByTestId("confirm-ok").click()
  const result = page.getByTestId("inbox-result")
  await expect(result).toContainText("對方是詐騙")
  await expect(result).toContainText("識破並報案")
})
