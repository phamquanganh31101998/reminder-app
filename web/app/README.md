# App người dùng (PWA)

App nhắc việc cho người dùng: React + Vite + TypeScript, cài lên iPhone như app thật
(Safari → Chia sẻ → Thêm vào Màn hình chính) và nhận thông báo bằng Web Push.

```bash
npm install
npm run dev      # http://localhost:5174 (proxy /api -> http://localhost:8000)
npm run lint
npm run build
```

File quan trọng:

| File | Vai trò |
|---|---|
| `public/manifest.webmanifest` | tên, icon, `display: standalone` → cài được như app |
| `public/sw.js` | service worker: nhận sự kiện `push`, hiện thông báo, mở app khi bấm |
| `src/push.ts` | xin quyền, subscribe với push service, gửi subscription lên API |
| `index.html` | thẻ `apple-touch-icon`, `apple-mobile-web-app-*` cho iOS |
