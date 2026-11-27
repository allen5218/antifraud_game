// 訊息分頁的手機推播。vite-plugin-pwa 產生的 service worker 用 importScripts 載入這支。
// 後端送來 {title, body, url, tag}（app/inbox/push.py）。

self.addEventListener("push", (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = { body: event.data ? event.data.text() : "" }
  }
  const url = data.url || "/messages"
  event.waitUntil(
    self.registration.showNotification(data.title || "識詐練習場", {
      body: data.body || "你有一則新訊息",
      icon: "/pwa-192.png",
      badge: "/pwa-192.png",
      tag: data.tag || url,
      data: { url },
    }),
  )
})

self.addEventListener("notificationclick", (event) => {
  event.notification.close()
  const url = event.notification.data?.url || "/messages"
  event.waitUntil(
    self.clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then((windows) => {
        for (const client of windows) {
          if ("focus" in client) {
            client.navigate(url)
            return client.focus()
          }
        }
        return self.clients.openWindow(url)
      }),
  )
})
