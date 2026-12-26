import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backend = 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: Object.fromEntries(
      ['/voice', '/speak', '/agent', '/doc', '/draft', '/tasks', '/steps'].map((path) => [path, backend]),
    ),
  },
})
