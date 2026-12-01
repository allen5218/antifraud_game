/**
 * 手機推播（PWA Web Push）。service worker 的 push 事件處理在 `public/push-sw.js`。
 * iPhone 要把網站加到主畫面（iOS 16.4 以上）才有推播。
 */

export type PushState =
  | "unsupported" // 瀏覽器不支援
  | "ios-needs-home" // iPhone 還沒加到主畫面
  | "denied" // 玩家拒絕過通知
  | "off"
  | "on"

function isIos(): boolean {
  return /iPad|iPhone|iPod/.test(navigator.userAgent)
}

function isStandalone(): boolean {
  return (
    window.matchMedia?.("(display-mode: standalone)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  )
}

export function pushSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  )
}

async function registration(): Promise<ServiceWorkerRegistration | null> {
  if (!("serviceWorker" in navigator)) return null
  return (await navigator.serviceWorker.getRegistration()) ?? null
}

export async function pushState(): Promise<PushState> {
  if (!pushSupported())
    return isIos() && !isStandalone() ? "ios-needs-home" : "unsupported"
  if (Notification.permission === "denied") return "denied"
  const reg = await registration()
  const sub = await reg?.pushManager.getSubscription()
  return sub ? "on" : "off"
}

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const padded = `${base64url}${"=".repeat((4 - (base64url.length % 4)) % 4)}`
  const raw = atob(padded.replace(/-/g, "+").replace(/_/g, "/"))
  const bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
  return bytes
}

function b64(buffer: ArrayBuffer | null): string {
  if (!buffer) return ""
  return btoa(String.fromCharCode(...new Uint8Array(buffer)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "")
}

/** 跟玩家要通知權限並訂閱，回傳要送給後端的資料；拒絕或不支援回 null */
export async function subscribePush(
  publicKey: string,
): Promise<{ endpoint: string; p256dh: string; auth: string } | null> {
  if (!pushSupported()) return null
  const permission = await Notification.requestPermission()
  if (permission !== "granted") return null
  const reg = await navigator.serviceWorker.ready
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: keyBytes(publicKey),
    }))
  return {
    endpoint: sub.endpoint,
    p256dh: b64(sub.getKey("p256dh")),
    auth: b64(sub.getKey("auth")),
  }
}

export async function unsubscribePush(): Promise<string | null> {
  const reg = await registration()
  const sub = await reg?.pushManager.getSubscription()
  if (!sub) return null
  await sub.unsubscribe()
  return sub.endpoint
}
