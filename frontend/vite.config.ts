import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  server: {
    headers: { 'Referrer-Policy': 'no-referrer-when-downgrade' }, // for Google's button on localhost
    proxy: {
      '^/(account|voice|speak|agent|doc|draft|tasks|steps|today|calendar)': {
        target: 'http://127.0.0.1:8000',
        // When the backend breaks off, tell the browser too, or it waits for the rest forever.
        configure: (proxy) =>
          proxy.on('proxyRes', (answer, _, page) => answer.on('error', () => page.destroy())),
      },
    },
  },
})
