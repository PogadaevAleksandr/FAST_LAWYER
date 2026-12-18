import react, { reactCompilerPreset } from '@vitejs/plugin-react'
import babel from '@rolldown/plugin-babel'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    babel({ presets: [reactCompilerPreset()] })
  ],
  server: {
    port: 3000,          // ✅ Запускаем фронтенд на порту 3000
    strictPort: true,    // ✅ Если 3000 занят, Vite выдаст ошибку, а не переключится на 5173
    proxy: {
      '/api': {          // ✅ Все запросы, начинающиеся с /api, идут на Django
        target: 'http://localhost:8000',
        changeOrigin: true,
        secure: false,
      },
    },
  },
})