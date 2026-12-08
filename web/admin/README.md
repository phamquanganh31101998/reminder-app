# Web admin

Trang quản trị của Reminder App (React + Vite + TypeScript). Cách chạy: xem README ở thư mục gốc.

```bash
npm install
npm run dev      # http://localhost:5173 (proxy /api -> http://localhost:8000)
npm run lint
npm run build    # ra thư mục dist/ (file tĩnh)
```

Biến môi trường:

| Biến | Dùng khi | Mặc định |
|---|---|---|
| `API_PROXY_TARGET` | `npm run dev`: backend mà Vite proxy tới | `http://localhost:8000` |
| `VITE_API_BASE` | lúc build: đường dẫn gốc của API | `/api` |
