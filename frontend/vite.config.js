import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

// /api는 백엔드(Django)로 넘긴다. 같은 주소(5173)로 부르니까 세션 쿠키·CSRF가 CORS 없이 된다.
// changeOrigin: false — Host를 5173 그대로 둬야 Django CSRF의 Origin 검사(Origin = Host)를 통과한다.
// 노트북에서 직접: 백엔드 컨테이너가 8001로 열려 있다. compose 안에서는 VITE_API_TARGET=http://backend:8000
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [vue()],
    server: {
      host: true,
      port: 5173,
      proxy: { '/api': { target: env.VITE_API_TARGET || 'http://localhost:8001', changeOrigin: false } },
    },
  }
})
