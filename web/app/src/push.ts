// Bật/tắt Web Push trên thiết bị này.
//
// Lưu ý cho iPhone (iOS 16.4+):
//  - Chỉ có push khi app đã được "Thêm vào Màn hình chính" và mở từ icon đó.
//    Mở bằng Safari thường thì không có PushManager.
//  - Hỏi quyền thông báo PHẢI xảy ra ngay trong lần bấm nút của người dùng.
//    Vì vậy enablePush() gọi Notification.requestPermission() trước mọi lệnh await khác.
//  - Cần HTTPS (localhost là ngoại lệ, nhưng iPhone không mở được localhost của máy tính).

import { api } from './api'

export function isIOS(): boolean {
  return /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1) // iPad đời mới
}

/** Đang chạy như app cài trên màn hình chính (không phải tab trình duyệt). */
export function isStandalone(): boolean {
  return (
    window.matchMedia('(display-mode: standalone)').matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  )
}

export function pushSupported(): boolean {
  return (
    window.isSecureContext &&
    'serviceWorker' in navigator &&
    'PushManager' in window &&
    'Notification' in window
  )
}

export async function registerServiceWorker(): Promise<void> {
  if (!('serviceWorker' in navigator)) return
  try {
    await navigator.serviceWorker.register('/sw.js')
  } catch (err) {
    console.warn('service worker registration failed', err)
  }
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  if (!pushSupported()) return null
  const reg = await navigator.serviceWorker.ready
  return reg.pushManager.getSubscription()
}

// Khoá VAPID dạng base64url → mảng byte cho pushManager.subscribe().
function base64UrlToBytes(value: string): Uint8Array<ArrayBuffer> {
  const padded = (value + '='.repeat((4 - (value.length % 4)) % 4))
    .replace(/-/g, '+')
    .replace(/_/g, '/')
  const raw = atob(padded)
  const bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
  return bytes
}

export async function enablePush(): Promise<void> {
  // 1. Hỏi quyền NGAY (vẫn còn trong cú bấm của người dùng).
  const permission = await Notification.requestPermission()
  if (permission !== 'granted') {
    throw new Error(
      permission === 'denied'
        ? 'Bạn đã chặn thông báo. Bật lại trong Cài đặt → Thông báo → Reminder.'
        : 'Chưa cấp quyền thông báo.',
    )
  }

  // 2. Đăng ký với push service của hãng (Apple/Google) bằng khoá công khai của server.
  const { public_key } = await api.webPushConfig()
  const reg = await navigator.serviceWorker.ready
  let sub = await reg.pushManager.getSubscription()
  if (!sub) {
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true, // bắt buộc: mỗi push đều phải hiện thông báo
      applicationServerKey: base64UrlToBytes(public_key),
    })
  }

  // 3. Gửi subscription lên server để worker biết gửi tới đâu.
  const json = sub.toJSON()
  await api.subscribePush({
    endpoint: sub.endpoint,
    keys: { p256dh: json.keys?.p256dh ?? '', auth: json.keys?.auth ?? '' },
  })
}

export async function disablePush(): Promise<void> {
  const sub = await currentSubscription()
  if (!sub) return
  await api.unsubscribePush(sub.endpoint).catch(() => {})
  await sub.unsubscribe()
}
