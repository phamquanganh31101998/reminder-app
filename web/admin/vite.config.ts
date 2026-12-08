import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// Gọi API qua đường dẫn /api (cùng origin) thay vì gọi thẳng localhost:8000:
// - dev: Vite proxy /api -> backend (không cần CORS)
// - sau này (Docker/VPS): reverse proxy (nginx/Caddy) làm đúng việc này
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: env.API_PROXY_TARGET || 'http://localhost:8000',
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ''),
        },
      },
    },
  }
})
