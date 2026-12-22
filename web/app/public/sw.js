// Service worker của PWA. Chạy nền, tách khỏi trang: vẫn nhận được push khi app đã đóng.
//
// Cố ý KHÔNG cache file (không chạy offline): app nhắc việc cần mạng để đọc/ghi dữ liệu,
// và bỏ cache giúp tránh lỗi "đã deploy bản mới mà điện thoại vẫn chạy bản cũ".

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

// Push service (Apple/Google) chuyển thông báo tới đây. Backend gửi JSON {title, body, url}.
self.addEventListener('push', (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = { body: event.data ? event.data.text() : '' }
  }
  // iOS bắt buộc: mỗi push PHẢI hiện một thông báo. Push "im lặng" nhiều lần sẽ bị
  // Safari thu hồi quyền push của app.
  event.waitUntil(
    self.registration.showNotification(data.title || 'Reminder', {
      body: data.body || '',
      icon: '/icons/icon-192.png',
      badge: '/icons/icon-192.png',
      data: { url: data.url || '/' },
    }),
  )
})

// Bấm vào thông báo → mở app (hoặc đưa cửa sổ đang mở lên trước).
self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const url = event.notification.data?.url || '/'
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
      for (const w of windows) {
        if ('focus' in w) return w.focus()
      }
      return self.clients.openWindow(url)
    }),
  )
})
